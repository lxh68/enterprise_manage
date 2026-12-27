// Fixed same-origin API surface. No keys, employee identities or legacy service URLs here.
export class EmailApi {
  constructor(fetcher = globalThis.fetch.bind(globalThis)) { this.fetcher = fetcher; }
  async request(path, payload) {
    const options = { credentials: 'same-origin', cache: 'no-store', redirect: 'error' };
    if (payload !== undefined) Object.assign(options, { method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Kulon-Demo': '1' }, body: JSON.stringify(payload) });
    const response = await this.fetcher(path, options);
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw Object.assign(new Error(error.message || `请求失败 (${response.status})`), { code: error.code });
    }
    return response;
  }
  async bootstrap() { return (await this.request('/api/email/v1/bootstrap')).json(); }
  async products(filters) { return (await this.request(`/api/catalog/v1/products?${new URLSearchParams(filters)}`)).json(); }
  async prepare(payload) { return (await this.request('/api/email/v1/prepare', payload)).json(); }
  async export(payload) { return this.request('/api/email/v1/exports', payload); }
}

export class NativeEmailApi {
  constructor(invoke = (method, args) => {
    if (!globalThis.tkwry?.invoke) throw new Error('原生邮件通信尚未就绪，请重新打开模块。');
    return globalThis.tkwry.invoke(method, args);
  }) { this.invoke = invoke; }
  async action(method, payload = {}) {
    const response = await this.invoke(method, { payload });
    if (!response || response.ok !== true) {
      throw Object.assign(new Error(response?.error?.message || '原生邮件请求失败'),
        { code: response?.error?.code || 'UNAVAILABLE' });
    }
    return response.result;
  }
  async readAction(method, payload) {
    // tkwry can resync its navigation epoch after this document has begun loading.
    // Only repeat read-only requests, never exports or expired-session failures.
    for (let attempt = 0; ; attempt += 1) {
      try { return await this.action(method, payload); }
      catch (error) {
        if (attempt >= 3 || error?.name !== 'RpcCancelledError'
            || error?.message !== 'rpc cancelled by navigation') throw error;
        await new Promise(resolve => setTimeout(resolve, 150 * (attempt + 1)));
      }
    }
  }
  bootstrap() { return this.readAction('email_bootstrap'); }
  products(filters) { return this.readAction('email_products', filters); }
  prepare(payload) { return this.readAction('email_prepare', payload); }
  saveDraft(draft, revision) { return this.action('email_save_draft', {draft, revision}); }
  openMailto(url) { return this.action('email_open_mailto', {url}); }
  async trackOutput(request, url) {
    return this.action('email_track_output', { request, url, event_id: crypto.randomUUID() });
  }
  async export(payload) {
    const result = await this.action('email_export', payload);
    if (payload.format === 'eml' && result.kind === 'eml' && result.contentType === 'message/rfc822') {
      return new Response(result.body, { headers: { 'content-type': 'message/rfc822' } });
    }
    if (payload.format === 'png' && result.kind === 'png-render-input' && result.contentType === 'text/html') {
      return new Response(JSON.stringify(result), { headers: { 'content-type': 'application/json' } });
    }
    throw new Error('原生导出响应类型不符');
  }
}

export function createEmailApi(search = globalThis.location?.search || '') {
  // A native-host failure must never silently fall back to the synthetic HTTP API.
  return new URLSearchParams(search).get('transport') === 'native' ? new NativeEmailApi() : new EmailApi();
}

export function toRequest(state, format = 'preview') {
  return { contract_version: 'email-v1', catalog_version: state.catalogVersion,
    template_id: state.templateId, salesperson_id: state.salespersonId, format,
    products: state.products.map(p => ({ brand: p.brand, model: p.model,
      ...('unit_price_override' in p ? { unit_price_override: p.unit_price_override } : {}),
      ...('description_override' in p ? { description_override: p.description_override } : {}),
      ...('highlights_override' in p ? { highlights_override: [...p.highlights_override] } : {}) })),
    content: structuredClone(state.content) };
}

export function signatureReadiness(selected, signatures) {
  if (!signatures.length) return '当前账号没有可用的业务员签名，请联系管理员核对业务员分配与邮箱配置。';
  if (!selected) return '请先在左侧选择获授权的业务员签名，选择后会自动生成预览。';
  if (!signatures.some(signature => signature.id === selected)) return '所选业务员签名不可用，请重新选择获授权的签名。';
  return '';
}

export function initialSignature(signatures) {
  return signatures[0]?.id || '';
}

export class LatestRequest {
  constructor() { this.version = 0; }
  invalidate() { this.version += 1; }
  async run(work, apply, failed) {
    const version = ++this.version;
    try {
      const value = await work();
      if (version === this.version) apply(value);
    } catch (error) { if (version === this.version) failed(error); }
  }
}
