import test from 'node:test';
import assert from 'node:assert/strict';
import { compilePreparedEmail } from '../modules/email/compiler-adapter.js';
import { exportPreparedEmail } from '../modules/email/export-adapter.mjs';
import { builtinTemplates } from '../modules/email/vendor/core/templates.js';
import { normalizeEmailData, groupProductRows } from '../modules/email/vendor/core/schema.js';
import { imageReferences } from '../modules/email/vendor/core/email-export.js';
import { readFileSync } from 'node:fs';

const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg==', 'base64');
const fetcher = async () => new Response(png, { headers: { 'content-type': 'image/png' } });
// Any accidental call outside the injected mock fails; tests never access the network.
globalThis.fetch = async () => { throw new Error('Network forbidden in offline tests'); };
const payload = (templateId = 'classic-brand') => ({ templateId, salespersonKey: 'Brown',
  subject: 'Synthetic snapshot', products: [{ model: 'SYNTHETIC-24', price: null, originalPrice: null,
    currency: 'USD', availability: 'Quote on request' }] });

test('unknown signature/template and more than eight products never fall back silently', () => {
  assert.throws(() => compilePreparedEmail({ ...payload(), salespersonKey: '' }));
  assert.throws(() => compilePreparedEmail({ ...payload(), templateId: 'unknown' }));
  assert.throws(() => compilePreparedEmail({ ...payload(), products: Array(9).fill(payload().products[0]) }));
});

test('unknown and blank original prices remain null, including custom quoted prices', () => {
  for (const value of [null, '', undefined, false]) {
    const result = normalizeEmailData({ products: [{ model: 'SYNTHETIC', price: null, originalPrice: value }] });
    assert.equal(result.products[0].originalPrice, null);
  }
  const result = compilePreparedEmail({ ...payload(), products: [{ model: 'SYNTHETIC', price: '9.99', originalPrice: null }] });
  assert.equal(result.data.products[0].originalPrice, null);
  assert.equal(result.data.products[0].price, 9.99);
});

test('blank edits do not resurrect template legacy alias defaults', () => {
  const result = compilePreparedEmail({ ...payload('medical-power'), fitReason: '', scenariosText: '' });
  assert.equal(result.data.fitReason, '');
  assert.deepEqual(result.data.scenarios, []);
});

test('personalized copy stays in body paragraphs and the footer has no long fit explanation', () => {
  const body = 'Verified customer business.\n\nA relevant cooperation angle.\n\nCould we discuss your application?';
  for (const template of builtinTemplates) {
    const result = compilePreparedEmail({...payload(template.id), intro:body, fitReason:'',
      nextStep:template.defaults?.nextStep || '', ctaLabel:template.defaults?.ctaLabel || '', closing:''});
    assert.equal(result.data.intro,body);
    assert.equal(result.data.fitReason,'');
    assert.equal(result.data.nextStep,template.defaults?.nextStep || '');
    assert.equal(result.html.split('Verified customer business.').length-1,1);
    assert.equal(result.html.split('A relevant cooperation angle.').length-1,1);
  }
});

assert.equal(builtinTemplates.length, 17);
test('every template carries defaults and classic-brand renders a mailto CTA button', () => {
  for (const template of builtinTemplates) {
    assert.ok(template.defaults, `template ${template.id} is missing a defaults block`);
    assert.equal(template.defaults.ctaLabel, 'Request a Quotation', `template ${template.id} ctaLabel`);
  }
  const result = compilePreparedEmail(payload('classic-brand'));
  assert.ok(result.html.includes('Request a Quotation'), 'classic-brand must render the CTA label');
  assert.match(result.html, /href="mailto:[^"]+"/, 'classic-brand CTA must link to mailto:');
});
test('product rows balance counts without trailing empty cells', () => {
  const expected = [[], [1], [2], [3], [4], [3, 2], [3, 3], [4, 3], [4, 4]];
  for (let count = 0; count <= 8; count++) {
    const products = Array.from({ length: count }, (_, i) => i);
    const rows = groupProductRows(products);
    assert.deepEqual(rows.map(row => row.length), expected[count]);
    assert.deepEqual(rows.flat(), products);
  }
});

test('UDP uses distinct specification photographs in preview and PNG/EML, never the banner', async () => {
  const catalog = JSON.parse(readFileSync(new URL('../service_resources/email/catalog.json', import.meta.url), 'utf8')).products;
  const photographs = new Set();
  for (const series of ['UDP-200', 'UDP-300', 'UDP-400']) {
    const product = catalog.find(p => p.model === `${series}-4.2`);
    assert.equal(product.imageSource, 'official_specification_asset');
    assert.equal(product.imageScope, 'series');
    assert.match(product.imageUrl, /^data:image\/jpeg;base64,/);
    assert.equal(product.source.image_extraction.page, 1);
    photographs.add(product.imageUrl);
    const data = { ...payload('display-power'), products: [{ ...product, originalPrice: product.price }] };
    assert.ok(compilePreparedEmail(data).html.includes(product.imageUrl));
    const pngInput = await exportPreparedEmail(data, 'png', { fetcher });
    assert.ok(pngInput.body.includes(product.imageUrl));
    const eml = await exportPreparedEmail(data, 'eml', { fetcher });
    assert.match(eml.body, /Content-Type: image\/jpeg/);
    assert.ok(!eml.body.includes('20260922_061120UDP_en.jpg'));
  }
  assert.equal(photographs.size, 3);
});
test('showcase models exist in the authoritative catalog and render every selected card in order', () => {
  const catalog = JSON.parse(readFileSync(new URL('../service_resources/email/catalog.json', import.meta.url), 'utf8')).products;
  for (const template of builtinTemplates) {
    const products = template.defaultModels.map(model => {
      const record = catalog.find(p => p.brand === 'MEANWELL' && p.model === model);
      assert.ok(record, `${template.id}: missing ${model}`);
      return { ...record, originalPrice: record.price };
    });
    assert.ok(products.length <= 8);
    const result = compilePreparedEmail({ ...payload(template.id), products });
    const slots = products.length + (template.emptyShowcaseSeries?.length || 0);
    assert.deepEqual([...result.html.matchAll(/data-product-row="(\d+)"/g)].map(m => Number(m[1])),
      groupProductRows(Array(slots)).map(row => row.length), template.id);
    const copyCells = [...result.html.matchAll(/<td\b[^>]*data-product-copy="true"[^>]*>/g)];
    assert.equal(copyCells.length, products.length, template.id);
    for (const [cell] of copyCells) assert.doesNotMatch(cell, /\bheight[=:]/, template.id);
    let previous = -1;
    for (const product of products) {
      const position = result.html.indexOf(`>${product.model}</div>`);
      assert.ok(position > previous, `${template.id}: product missing or out of order: ${product.model}`);
      previous = position;
      if (template.id !== 'classic-brand') {
        assert.ok(result.html.includes(template.productPresentation[product.model].title), product.model);
      }
    }
    if (template.id === 'display-power') {
      assert.equal(products.length, 3);
      assert.equal(products[0].model, 'UDP-200-4.2');
      assert.equal(products[1].model, 'UHP-200-4.2');
      assert.ok(result.html.includes('UDP Series'));
    }
    if (template.id === 'high-bay-power') {
      assert.ok(result.html.includes('Recommended High Bay LED Drivers'));
      assert.ok(result.html.includes('HBG-P Series'));
      assert.ok(!result.html.includes('Recommended Outdoor LED Driver Solutions'));
    }
  }
});

for (const template of builtinTemplates) {
  test(`${template.id}: preview and offline PNG/EML retain snapshot subject and inquiry`, async () => {
    const data = payload(template.id);
    const preview = compilePreparedEmail(data);
    assert.equal(preview.subject, 'Synthetic snapshot');
    assert.ok(preview.html.length > 1000);
    assert.equal(preview.data.products[0].price, null);
    const input = await exportPreparedEmail(data, 'png', { fetcher });
    assert.equal(input.kind, 'png-render-input');
    assert.equal(input.contentType, 'text/html');
    assert.equal(input.subject, preview.subject);
    assert.ok(imageReferences(input.body).every(url => url.startsWith('data:')));
    const eml = await exportPreparedEmail(data, 'eml', { fetcher });
    assert.equal(eml.contentType, 'message/rfc822');
    assert.match(eml.body, /multipart\/related/);
    assert.match(eml.body, /multipart\/alternative/);
    assert.ok((eml.body.match(/Content-ID:/g) || []).length > 0);
  });
  test(`${template.id}: product description overrides survive preview and export safely`, async () => {
    const data = payload(template.id);
    const copy = 'Custom copy <b>text only</b> & verified';
    data.products[0].descriptionOverride = copy;
    const result = compilePreparedEmail(data);
    assert.ok(result.html.includes('Custom copy &lt;b&gt;text only&lt;/b&gt; &amp; verified'));
    assert.ok(result.plainText.includes(copy));
    const pngInput = await exportPreparedEmail(data, 'png', { fetcher });
    assert.ok(pngInput.body.includes('Custom copy &lt;b&gt;text only&lt;/b&gt; &amp; verified'));
    data.products[0].descriptionOverride = '';
    assert.equal(compilePreparedEmail(data).data.products[0].descriptionOverride, '');
    delete data.products[0].descriptionOverride;
    assert.equal(compilePreparedEmail(data).html, compilePreparedEmail(payload(template.id)).html);
  });
}
