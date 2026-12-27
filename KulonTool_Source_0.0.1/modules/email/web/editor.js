import { createEmailApi, LatestRequest, toRequest, signatureReadiness, initialSignature } from './bridge.js';
import { createPreviewViewport } from './preview-viewport.js';
import { compilePreparedEmail } from '../compiler-adapter.js';
import { builtinTemplates } from '../vendor/core/templates.js';
import { escapeHtml, escapeAttribute, formatPrice, priceNote } from '../vendor/core/compiler.js';

const $ = id => document.getElementById(id);
const api = createEmailApi();
// mailto: links cannot navigate inside the sandboxed preview; the host opens the
// default mail client instead. Non-native transports show a copy hint.
const previewViewport = createPreviewViewport($('email-preview'), document.querySelector('.email-stage'), window, {
  onMailto: async url => {
    if (typeof api.openMailto !== 'function') {
      status('当前运行环境不支持直接唤起邮件客户端，请复制邮箱后手动发送。', true);
      return;
    }
    try { await api.openMailto(url); }
    catch (error) { status(error.message || '无法打开邮件客户端，请复制邮箱后手动发送。', true); }
  },
});
const previewRequests = new LatestRequest(), catalogRequests = new LatestRequest();
const drafts = new Map();
const state = { catalogVersion: '', templateId: 'classic-brand', salespersonId: '', products: [], content: {} };
const fields = { subject: 'email-subject-input', hero_title: 'hero-title', hero_highlight: 'hero-highlight',
  hero_description: 'hero-description', next_step: 'next-step', cta_label: 'cta-label', intro: 'intro-copy',
  scenarios_text: 'application-cards', fit_reason: 'fit-copy', closing: 'closing-copy' };
const defaults = { subject: 'subject', hero_title: 'heroTitle', hero_highlight: 'heroHighlight',
  hero_description: 'heroDescription', next_step: 'nextStep', cta_label: 'ctaLabel', intro: 'intro',
  scenarios_text: 'applications', fit_reason: 'fit', closing: 'closing' };
let products = [], offset = 0, loadVersion = 0, loading = false, exportBusy = false, templateReady = false;
let demoMode = true, availableTemplates = builtinTemplates;
let signatures = [], capabilities = { copy_available: false, export_available: false };
let autosaveReady = false, draftRevision = -1, saveTimer;
const previewImages = 'data: https://meanwell.business https://www.meanwell.com.cn https://meanwell.com.cn https://www.meanwell.com https://pub-161d31c7e4b54d4883f5edb4302ecaf3.r2.dev';
const status = (message, error = false) => { $('copy-status').textContent = message; $('copy-status').className = `copy-status ${error ? 'error' : ''}`; };
const template = () => availableTemplates.find(t => t.id === state.templateId);
const key = p => JSON.stringify([p.brand, p.model]);
// Move existing controls instead of recreating them: values, focus handlers and
// marketing handoff IDs remain shared with the full editor.
const supplementaryFields = ['market-name', 'hero-description', 'hero-title', 'application-cards', 'fit-copy'].map(id => {
  const field = $(id);
  const node = id === 'hero-title' ? field.closest('.form-grid')
    : id === 'fit-copy' ? field.closest('.field-with-ai') : field.closest('label');
  const anchor = document.createComment(`editor-field:${id}`);
  node.before(anchor);
  return { node, anchor };
});
function configureTemplateFields(id) {
  const campaign = id !== 'classic-brand';
  const details = $('template-extra-settings');
  for (const { node, anchor } of supplementaryFields) {
    if (campaign) $('template-extra-fields').appendChild(node);
    else anchor.after(node);
  }
  // Contact history is displayed only by the classic layout. Do not present
  // an input that cannot affect a campaign email.
  $('previous-count-field').hidden = campaign;
  $('market-field').title = campaign ? '客户资料，不会直接显示在专题模板正文中。' : '';
  details.hidden = !campaign;
  details.open = false;
}
$('email-preview').addEventListener('load', () => {
  $('email-preview').contentDocument?.addEventListener('click', event => {
    if (event.target.closest('a')) event.preventDefault();
  });
});

function collect() {
  state.salespersonId = $('salesperson-select').value;
  state.content = Object.fromEntries(Object.entries(fields).map(([name, id]) => [name, $(id).value]));
  state.content.compatibility_mode = $('compatibility-mode').getAttribute('aria-pressed') === 'true';
  state.content.client = { company: $('company-name').value, contact: $('contact-name').value,
    market: $('market-name').value, previous_contact_count: Number($('previous-count').value) };
  return structuredClone(state);
}

function currentDraft() {
  const current = collect();
  return { template_id: current.templateId, salesperson_id: current.salespersonId,
    products: current.products, content: current.content };
}

async function saveDraft() {
  if (!autosaveReady || !api.saveDraft) return;
  clearTimeout(saveTimer);
  await api.saveDraft(currentDraft(), ++draftRevision);
}

function scheduleDraftSave() {
  if (!autosaveReady || !api.saveDraft) return;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => { void saveDraft().catch(() => {}); }, 0);
}

async function restoreDraft(draft) {
  if (!draft || !availableTemplates.some(item => item.id === draft.template_id)) return false;
  if (!draft.content || !Array.isArray(draft.products) || draft.products.length > 8) return false;
  await applyTemplate(draft.template_id, true);
  $('template-select').value = draft.template_id;
  if (signatures.some(item => item.id === draft.salesperson_id))
    $('salesperson-select').value = draft.salesperson_id;
  state.products = structuredClone(draft.products);
  const content = draft.content;
  for (const [name, id] of Object.entries(fields))
    if (typeof content[name] === 'string') $(id).value = content[name];
  const client = content.client || {};
  for (const [name, id] of [['company', 'company-name'], ['contact', 'contact-name'], ['market', 'market-name']])
    if (typeof client[name] === 'string') $(id).value = client[name];
  if (Number.isInteger(client.previous_contact_count))
    $('previous-count').value = String(client.previous_contact_count);
  const compatibility = content.compatibility_mode === true;
  $('compatibility-mode').setAttribute('aria-pressed', String(compatibility));
  $('compatibility-mode').textContent = compatibility ? '关闭兼容模式' : '开启兼容模式';
  selected(); renderEmail();
  return true;
}

async function compileCurrent(format) {
  const current = collect();
  const pending = signatureReadiness(current.salespersonId, signatures);
  if (pending) throw new Error(pending);
  const snapshot = toRequest(current, format);
  const prepared = await api.prepare(snapshot);
  return { result: compilePreparedEmail(prepared), snapshot };
}

function renderEmail() {
  const current = collect();
  scheduleDraftSave();
  const pending = signatureReadiness(current.salespersonId, signatures);
  for (const id of ['copy-rich-email', 'copy-html-source']) $(id).disabled = !!pending || !capabilities.copy_available;
  for (const id of ['export-png', 'export-eml']) $(id).disabled = !!pending || !capabilities.export_available;
  $('signature-status').textContent = pending;
  if (pending) {
    previewRequests.invalidate();
    $('subject-preview').textContent = '等待选择业务员签名';
    previewViewport.update('');
    status(pending);
    return;
  }
  const snapshot = toRequest(current);
  previewRequests.run(async () => compilePreparedEmail(await api.prepare(snapshot)), result => {
    $('subject-preview').textContent = `Subject: ${result.subject}`;
    // Previews never execute scripts, open popups, navigate links or gain native bridge access.
    previewViewport.update(`<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${demoMode ? 'data:' : previewImages}; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><div id="preview-content" style="display:flow-root;width:720px;">${result.html}</div>`);
    status(demoMode ? '预览已更新。开发样例未加载外部图片；导出使用占位图验证流程。' : '预览已更新。');
  }, error => {
    $('subject-preview').textContent = '预览尚未更新';
    $('email-preview').srcdoc = '';
    status(error.message, true);
  });
}

function selected() {
  $('selected-products').innerHTML = state.products.length ? state.products.map((p, index) => {
    const current = 'unit_price_override' in p ? p.unit_price_override : p.price;
    const modified = 'unit_price_override' in p;
    return `<div class="selected-item"><div class="selected-item-top"><strong>${escapeHtml(p.model)}</strong>
      <span>${escapeHtml(p.brand)} · ${escapeHtml(p.category || '')}</span><button type="button" data-remove="${index}">移除</button></div>
      <div class="selected-price-row">${escapeHtml(p.currency)} <input aria-label="${escapeAttribute(p.model)} 自定义报价" type="number" min="0.01" step="0.01" data-price="${index}" value="${escapeAttribute(current ?? '')}" placeholder="询价">
      <span data-price-modified ${modified ? '' : 'hidden'}>已改价</span><button type="button" data-reset="${index}" ${modified ? '' : 'hidden'}>恢复原价</button></div>
      <label>产品描述（仅本次邮件）<textarea data-description="${index}" maxlength="2000" placeholder="输入内容替换右侧模板描述">${escapeHtml(p.description_override ?? '')}</textarea></label>
      <button type="button" data-description-reset="${index}">恢复模板说明</button>
      ${template().editableProductHighlights ? `<label>营销要点（每行一条，最多6条）<textarea data-highlights="${index}">${escapeHtml((p.highlights_override || []).join('\n'))}</textarea></label>` : ''}</div>`;
  }).join('') : '<p>尚未选择产品。</p>';
}

function add(product) {
  if (state.products.some(p => key(p) === key(product))) return;
  if (state.products.length >= 8) { status('最多选择8个产品。', true); return; }
  const highlights = template().defaultProductHighlights?.[product.model];
  state.products.push({ ...product, ...(highlights ? { highlights_override: [...highlights] } : {}) });
  selected(); renderEmail();
}

async function loadProducts(append = false) {
  const filters = { q: $('product-query').value.trim(), category: $('product-category').value,
    imageOnly: String($('product-image-only').checked), offset: String(append ? offset : 0), limit: '80' };
  catalogRequests.run(() => api.products(filters), result => {
    products = append ? [...products, ...result.products] : result.products;
    offset = products.length;
    $('catalog-meta').textContent = `${demoMode ? '合成目录：' : ''}匹配 ${result.total} 个，已显示 ${offset} 个。`;
    $('product-results').innerHTML = products.map((p, index) => `<article class="product-card">${p.imageUrl
      ? `<img src="${escapeAttribute(p.imageUrl)}" alt="${escapeAttribute(p.model)} 产品参考图" loading="lazy" referrerpolicy="no-referrer">`
      : '<div class="product-image-placeholder">暂无图片</div>'}<div>
      <strong>${escapeHtml(p.model)}</strong><span>${escapeHtml(p.brand)} · ${escapeHtml(p.category)}</span>
      <span>${formatPrice(p)}${priceNote(p) ? ' · ' + priceNote(p) : ''}</span>
      ${p.price != null && p.quoteDate ? `<span>历史报价 ${escapeHtml(p.quoteDate)}</span>` : ''}
      ${p.imageScope ? `<span>${p.imageScope === 'model' ? '型号图片' : p.imageScope === 'series' ? '系列参考图' : '图片范围待核对'}</span>` : ''}
      <button type="button" data-add="${index}">加入邮件</button></div></article>`).join('') || '<p>未找到产品。</p>';
    $('load-more-products').hidden = !result.hasMore;
  }, error => status(error.message, true));
}

async function applyTemplate(id, reset = false) {
  const current = collect();
  const { client, compatibility_mode, ...copy } = current.content;
  if (templateReady) drafts.set(state.templateId, { content: copy, products: structuredClone(state.products) });
  state.templateId = id;
  const entry = template();
  if (!entry) return;
  configureTemplateFields(id);
  $('template-description').textContent = entry.description;
  const draft = !reset && drafts.get(id);
  templateReady = true;
  for (const [name, field] of Object.entries(fields)) {
    if (draft) $(field).value = draft.content[name];
    else if (entry.defaults) $(field).value = entry.defaults[defaults[name]] || '';
    // Templates without a defaults block keep current field values instead of being wiped.
  }
  state.products = draft ? structuredClone(draft.products) : [];
  const version = ++loadVersion;
  loading = !draft;
  selected(); renderEmail();
  if (draft) { $('template-status').textContent = '已恢复本次打开期间的模板草稿。'; return; }
  $('template-status').textContent = '正在查找模板产品…';
  try {
    const matches = await Promise.all((entry.defaultModels || []).map(async model => {
      const result = await api.products({ q: model, imageOnly: 'false', limit: '10', offset: '0' });
      return result.products.find(p => p.model === model && p.brand === 'MEANWELL');
    }));
    if (version !== loadVersion) return;
    matches.filter(Boolean).forEach(add);
    const missing = (entry.defaultModels || []).filter((model, i) => !matches[i]);
    $('template-status').textContent = `模板已载入。${entry.emptyShowcaseSeries?.length ? `${entry.emptyShowcaseSeries.join('、')} 暂留空。` : ''}${missing.length ? `当前目录未找到：${missing.join('、')}。` : ''}`;
  } catch (error) { if (version === loadVersion) status(error.message, true); }
  finally { if (version === loadVersion) loading = false; }
}

async function download(blob, subject, extension, snapshot) {
  const url = URL.createObjectURL(blob), link = document.createElement('a');
  if (api.trackOutput) await api.trackOutput(snapshot, url).catch(() => {});
  link.href = url; link.download = `${(subject || 'KULON-email').replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').slice(0, 90)}.${extension}`;
  link.click(); setTimeout(() => URL.revokeObjectURL(url), 30000);
}

async function exportEmail(format) {
  if (exportBusy || loading) return status('请等待当前加载或导出完成。', true);
  exportBusy = true;
  let holder;
  try {
    const current = collect();
    const pending = signatureReadiness(current.salespersonId, signatures);
    if (pending) throw new Error(pending);
    const snapshot = toRequest(current, format);
    const response = await api.export(snapshot);
    const type = response.headers.get('content-type') || '';
    if (format === 'eml') {
      if (!type.startsWith('message/rfc822')) throw new Error('导出响应类型不符');
      await download(await response.blob(), snapshot.content.subject, 'eml', snapshot);
    } else {
      if (!type.startsWith('application/json')) throw new Error('PNG准备响应类型不符');
      const input = await response.json();
      if (input.kind !== 'png-render-input') throw new Error('尚未取得PNG渲染输入');
      holder = document.createElement('div');
      holder.style.cssText = 'position:fixed;left:-20000px;top:0;width:720px;background:white;';
      holder.innerHTML = input.body; document.body.appendChild(holder);
      await Promise.all([...holder.querySelectorAll('img')].map(img => img.decode()));
      const target = holder.firstElementChild, bounds = target.getBoundingClientRect();
      if (bounds.height > 14000) throw new Error('邮件过长，请减少内容');
      const blob = await window.htmlToImage.toBlob(target, { width: Math.ceil(bounds.width), height: Math.ceil(bounds.height),
        pixelRatio: 2, backgroundColor: '#fff', fontEmbedCSS: '' });
      if (!blob) throw new Error('浏览器未生成PNG');
      await download(blob, input.subject, 'png', snapshot);
    }
    status(demoMode ? '样例文件已下载：图片为占位图，仅供流程验证，不可作为正式客户邮件。' : '文件已交给桌面保存，请确认保存结果。');
  } catch (error) { status(error.message, true); }
  finally { holder?.remove(); exportBusy = false; }
}

async function initialize() {
  for (const id of ['company-name', 'contact-name', 'market-name']) $(id).value = '';
  for (const id of Object.values(fields)) $(id).value = '';
  $('previous-count').value = '0';
  const bootstrap = await api.bootstrap();
  if (bootstrap.contract_version !== 'email-v1') throw new Error('服务契约不兼容');
  demoMode = bootstrap.mode !== 'controlled';
  draftRevision = Number.isInteger(bootstrap.draft_revision) ? bootstrap.draft_revision : -1;
  signatures = bootstrap.signatures;
  capabilities = { copy_available: demoMode || bootstrap.copy_available === true,
                   export_available: demoMode || bootstrap.export_available === true };
  const signatureStatus = document.createElement('p');
  signatureStatus.id = 'signature-status'; signatureStatus.setAttribute('role', 'status');
  $('salesperson-select').after(signatureStatus);
  const themeLink = document.createElement('link');
  themeLink.rel = 'stylesheet'; themeLink.href = new URL('./host.css', import.meta.url).href;
  document.head.appendChild(themeLink);
  document.body.classList.toggle('host-dark', bootstrap.theme === 'dark');
  availableTemplates = demoMode ? builtinTemplates : builtinTemplates.filter(t => bootstrap.templates?.includes(t.id));
  if (!availableTemplates.length) throw new Error('服务尚未提供兼容邮件模板');
  if (!availableTemplates.some(t => t.id === state.templateId)) state.templateId = availableTemplates[0].id;
  state.catalogVersion = bootstrap.catalog_version;
  $('environment-banner').textContent = bootstrap.notice;
  $('salesperson-select').innerHTML = '<option value="">请选择获授权的签名</option>' + bootstrap.signatures.map(s =>
    `<option value="${escapeAttribute(s.id)}">${escapeHtml(s.label)}</option>`).join('');
  $('salesperson-select').value = initialSignature(bootstrap.signatures);
  $('template-select').innerHTML = availableTemplates.map(t => `<option value="${t.id}">${escapeHtml(t.name)}</option>`).join('');
  $('template-select').value = state.templateId;
  if (!demoMode) {
    for (const id of ['copy-rich-email', 'copy-html-source']) $(id).disabled = !bootstrap.copy_available;
    for (const id of ['export-png', 'export-eml']) {
      $(id).disabled = !bootstrap.export_available;
      if (!bootstrap.export_available) $(id).title = '当前服务尚未提供文件渲染能力，或没有导出权限';
    }
  }
  $('product-category').innerHTML = '<option value="">全部产品</option>' + bootstrap.categories.map(c => `<option value="${escapeAttribute(c)}">${escapeHtml(c)}</option>`).join('');
  $('product-image-only').checked = false;
  $('template-select').addEventListener('change', () => applyTemplate($('template-select').value));
  $('restore-template').addEventListener('click', () => applyTemplate(state.templateId, true));
  for (const id of [...Object.values(fields), 'company-name', 'contact-name', 'market-name', 'previous-count']) $(id).addEventListener('input', renderEmail);
  $('salesperson-select').addEventListener('change', () => { previewRequests.invalidate(); $('email-preview').srcdoc = ''; renderEmail(); });
  $('compatibility-mode').addEventListener('click', () => {
    const on = $('compatibility-mode').getAttribute('aria-pressed') !== 'true';
    $('compatibility-mode').setAttribute('aria-pressed', String(on));
    $('compatibility-mode').textContent = on ? '关闭兼容模式' : '开启兼容模式'; renderEmail();
  });
  $('product-results').addEventListener('click', event => { const button = event.target.closest('[data-add]'); if (button) add(products[Number(button.dataset.add)]); });
  $('product-results').addEventListener('error', event => {
    if (event.target.tagName !== 'IMG') return;
    const placeholder = document.createElement('div');
    placeholder.className = 'product-image-placeholder'; placeholder.textContent = '图片加载失败';
    event.target.replaceWith(placeholder);
  }, true);
  $('selected-products').addEventListener('click', event => {
    const remove = event.target.closest('[data-remove]'), reset = event.target.closest('[data-reset]');
    const restoreDescription = event.target.closest('[data-description-reset]');
    if (restoreDescription) delete state.products[Number(restoreDescription.dataset.descriptionReset)].description_override;
    if (remove) state.products.splice(Number(remove.dataset.remove), 1);
    if (reset) delete state.products[Number(reset.dataset.reset)].unit_price_override;
    if (remove || reset || restoreDescription) { selected(); renderEmail(); }
  });
  $('selected-products').addEventListener('change', event => {
    if (event.target.matches('[data-price]')) {
      const p = state.products[Number(event.target.dataset.price)];
      p.unit_price_override = event.target.value.trim() || null;
      const item = event.target.closest('.selected-item');
      item.querySelector('[data-price-modified]').hidden = false;
      item.querySelector('[data-reset]').hidden = false;
    } else if (event.target.matches('[data-description]')) {
      return; // input already updated state; do not replace the focused textarea on blur.
    } else if (event.target.matches('[data-highlights]')) {
      state.products[Number(event.target.dataset.highlights)].highlights_override = event.target.value.split('\n').map(s => s.trim()).filter(Boolean);
    } else return;
    renderEmail();
  });
  $('selected-products').addEventListener('input', event => {
    if (!event.target.matches('[data-description]')) return;
    state.products[Number(event.target.dataset.description)].description_override = event.target.value;
    renderEmail();
  });
  for (const id of ['load-products', 'product-category', 'product-image-only']) $(id).addEventListener(id === 'load-products' ? 'click' : 'change', () => loadProducts());
  $('product-query').addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); loadProducts(); } });
  $('load-more-products').addEventListener('click', () => loadProducts(true));
  for (const [id, rich] of [['copy-rich-email', true], ['copy-html-source', false]]) $(id).addEventListener('click', async () => {
    try {
      const { result, snapshot } = await compileCurrent('html');
      if (rich) await navigator.clipboard.write([new ClipboardItem({ 'text/html': new Blob([result.html], { type: 'text/html' }), 'text/plain': new Blob([result.plainText], { type: 'text/plain' }) })]);
      else await navigator.clipboard.writeText(result.html);
      status('已复制。');
      if (api.trackOutput) void api.trackOutput(snapshot).catch(() => {});
    } catch (error) { status(`复制失败：${error.message}`, true); }
  });
  $('export-png').addEventListener('click', () => exportEmail('png'));
  $('export-eml').addEventListener('click', () => exportEmail('eml'));
  await applyTemplate(state.templateId); await loadProducts();
  try {
    if (await restoreDraft(bootstrap.draft))
      status('已恢复本次登录期间的邮件草稿；请核对内容后继续。');
  } catch {
    status('草稿恢复未完成，编辑器仍可使用；请返回客户页面重新带入。', true);
  }
  autosaveReady = true;
}

initialize().catch(error => { $('environment-banner').textContent = '邮件模块连接失败'; status(error.message, true); });

// Desktop marketing changes customer copy while template definitions own products.
globalThis.kulonMarketing = {
  bodyCopy(content) {
    if (!content || typeof content !== 'object') throw new Error('营销正文不可用');
    const paragraphs = [];
    const normalized = value => value.replace(/\s+/g, ' ').trim().toLowerCase();
    for (const key of ['intro', 'fit_reason', 'next_step']) {
      if (content[key] !== undefined && typeof content[key] !== 'string') throw new Error('营销正文格式无效');
      for (const value of (content[key] || '').split(/\n\s*\n/)) {
        const paragraph = value.trim();
        if (paragraph && !normalized(paragraphs.join('\n\n')).includes(normalized(paragraph))) paragraphs.push(paragraph);
      }
    }
    const intro = paragraphs.join('\n\n');
    // An empty body is allowed: a draft whose generation failed still opens here so
    // the salesperson can write it, instead of losing the handoff at the last step.
    if (intro.length > 2200) throw new Error('营销正文过长，请精简到 2200 个字符以内');
    const result = {intro, fit_reason: '', closing: typeof content.closing === 'string' ? content.closing.trim() : ''};
    if (typeof content.subject === 'string' && content.subject.trim()) result.subject = content.subject.trim();
    return result;
  },
  ready: () => templateReady && !loading && !!$('salesperson-select').value,
  async apply(draft) {
    globalThis.kulonMarketingApplied = '';
    if (!draft || draft.product_policy !== 'template_default' || !availableTemplates.some(t => t.id === draft.template_id)) throw new Error('营销草稿模板不可用');
    const copy = this.bodyCopy(draft.content);
    $('template-select').value = draft.template_id;
    await applyTemplate(draft.template_id, true);
    $('company-name').value = draft.company;
    $('contact-name').value = draft.contact || '';
    $('market-name').value = draft.market;
    $('previous-count').value = '0';
    for (const [name, value] of Object.entries(copy)) if (fields[name]) $(fields[name]).value = value;
    selected(); renderEmail();
    await saveDraft();
    window.scrollTo(0, 0);
    document.querySelector('.email-stage').scrollTop = 0;
    globalThis.kulonMarketingApplied = draft.company;
  }
};
