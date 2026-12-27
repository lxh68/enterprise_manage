import test from 'node:test';
import assert from 'node:assert/strict';
import { EmailApi, NativeEmailApi, createEmailApi, LatestRequest, toRequest, signatureReadiness, initialSignature } from '../modules/email/web/bridge.js';

test('initial signature is the first authorized choice, or empty when none are authorized', () => {
  assert.equal(initialSignature([{id: 'carla'}, {id: 'charles'}]), 'carla');
  assert.equal(initialSignature([{id: 'eric'}]), 'eric');
  assert.equal(initialSignature([]), '');
});

test('unselected, missing and foreign signatures are distinct from an authorized selection', () => {
  const allowed = [{id: 'brown'}, {id: 'eric'}];
  assert.match(signatureReadiness('', allowed), /请先.*选择/);
  assert.match(signatureReadiness('', []), /没有可用.*管理员/);
  assert.match(signatureReadiness('other', allowed), /不可用/);
  assert.equal(signatureReadiness('eric', allowed), '');
  assert.match(signatureReadiness('', [{id: 'brown'}]), /请先.*选择/);
});

test('payload sends identities and explicit overrides, never client directory prices or permissions', () => {
  const state = { catalogVersion: 'v1', templateId: 'classic-brand', salespersonId: 'self',
    products: [{ brand: 'MEANWELL', model: 'SYNTHETIC', price: 999, currency: 'fake', imageUrl: 'file:///secret',
      unit_price_override: null, highlights_override: ['Marketing text'], description_override: '' }], content: { subject: 'Test' } };
  const payload = toRequest(state, 'eml');
  assert.deepEqual(payload.products, [{ brand: 'MEANWELL', model: 'SYNTHETIC', unit_price_override: null,
    highlights_override: ['Marketing text'], description_override: '' }]);
  state.content.subject = 'Edited after click';
  assert.equal(payload.content.subject, 'Test');
});

test('late preview success/error cannot replace the newer state', async () => {
  const state = new LatestRequest(), applied = [];
  let finish;
  const old = state.run(() => new Promise(resolve => { finish = resolve; }), value => applied.push(value), error => applied.push(error));
  await state.run(async () => 'new', value => applied.push(value), error => applied.push(error));
  finish('old'); await old;
  assert.deepEqual(applied, ['new']);
  let fail;
  const invalidated = state.run(() => new Promise((_resolve, reject) => { fail = reject; }), () => applied.push('bad'), () => applied.push('error'));
  state.invalidate(); fail(new Error('old')); await invalidated;
  assert.deepEqual(applied, ['new']);
});

test('API refuses redirects and exposes a structured session failure', async () => {
  let call;
  const api = new EmailApi(async (url, options) => {
    call = { url, options };
    return { ok: false, status: 403, json: async () => ({ code: 'SESSION_EXPIRED', message: '登录已失效' }) };
  });
  await assert.rejects(api.prepare({ test: true }), error => error.code === 'SESSION_EXPIRED');
  assert.equal(call.url, '/api/email/v1/prepare');
  assert.equal(call.options.redirect, 'error');
  assert.equal(call.options.credentials, 'same-origin');
});

test('native transport calls only named actions and never falls back to HTTP', async () => {
  const calls = [];
  const api = new NativeEmailApi(async (name, args) => {
    calls.push([name, args]);
    return { ok: true, result: { contract_version: 'email-v1' } };
  });
  assert.equal((await api.bootstrap()).contract_version, 'email-v1');
  await api.prepare({ format: 'preview' });
  await api.saveDraft({template_id: 'classic-brand'}, 1);
  assert.deepEqual(calls, [['email_bootstrap', { payload: {} }], ['email_prepare', { payload: { format: 'preview' } }],
    ['email_save_draft', {payload: {draft: {template_id: 'classic-brand'}, revision: 1}}]]);
  assert.ok(createEmailApi('?transport=native') instanceof NativeEmailApi);
  const failure = new NativeEmailApi(async () => ({ ok: false, error: { code: 'SESSION_EXPIRED', message: 'expired' } }));
  await assert.rejects(failure.bootstrap(), error => error.code === 'SESSION_EXPIRED');
});

test('native PNG input stays JSON and EML keeps its content type', async () => {
  const api = new NativeEmailApi(async (_name, { payload }) => ({ ok: true, result: payload.format === 'png'
    ? { kind: 'png-render-input', contentType: 'text/html', body: '<p>Test</p>' }
    : { kind: 'eml', contentType: 'message/rfc822', body: 'Synthetic MIME' } }));
  assert.equal((await api.export({ format: 'png' })).headers.get('content-type'), 'application/json');
  assert.equal((await api.export({ format: 'eml' })).headers.get('content-type'), 'message/rfc822');
});

test('native initialization recovers from navigation epoch cancellation only', async () => {
  const cancelled = () => Object.assign(new Error('rpc cancelled by navigation'), { name: 'RpcCancelledError' });
  let calls = 0;
  const api = new NativeEmailApi(async () => {
    if (++calls === 1) throw cancelled();
    return { ok: true, result: { contract_version: 'email-v1' } };
  });
  assert.equal((await api.bootstrap()).contract_version, 'email-v1');
  assert.equal(calls, 2);
  for (const [method, payload] of [['products', { q: 'RSP' }], ['prepare', { format: 'preview' }]]) {
    calls = 0;
    assert.equal((await api[method](payload)).contract_version, 'email-v1');
    assert.equal(calls, 2);
  }
  calls = 0;
  const expired = new NativeEmailApi(async () => {
    calls += 1;
    return { ok: false, error: { code: 'SESSION_EXPIRED', message: 'expired' } };
  });
  await assert.rejects(expired.bootstrap(), error => error.code === 'SESSION_EXPIRED');
  assert.equal(calls, 1);
  calls = 0;
  const broken = new NativeEmailApi(async () => { calls += 1; throw cancelled(); });
  await assert.rejects(broken.bootstrap(), { name: 'RpcCancelledError' });
  assert.equal(calls, 4);
  calls = 0;
  await assert.rejects(broken.export({ format: 'eml' }), { name: 'RpcCancelledError' });
  assert.equal(calls, 1);
});
