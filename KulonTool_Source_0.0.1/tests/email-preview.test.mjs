import test from 'node:test';
import assert from 'node:assert/strict';
import { keepScrollPosition, createPreviewViewport } from '../modules/email/web/preview-viewport.js';

test('resizing preserves both editor page and preview stage scroll offsets', () => {
  const stage = { scrollTop: 350, scrollLeft: 12 };
  const window = { scrollX: 0, scrollY: 900, scrollTo(x,y) { this.scrollX=x; this.scrollY=y; } };
  keepScrollPosition(stage, window, () => { stage.scrollTop=0; window.scrollY=0; });
  assert.equal(stage.scrollTop, 350);
  assert.equal(stage.scrollLeft, 12);
  assert.equal(window.scrollY, 900);
});

test('preview frame follows content size and ignores late measurements from old documents', () => {
  let load, resize;
  const style = {};
  const content = { getBoundingClientRect: () => ({height:1850.4}) };
  const document = {documentElement:{style:{}}, body:{style:{}},
    getElementById: () => content, addEventListener() {} };
  const frame = {style, contentDocument:document, addEventListener(name,fn) { if(name==='load') load=fn; }};
  const stage = { scrollTop:350, scrollLeft:0, addEventListener() {} };
  const window = {scrollX:0, scrollY:900, scrollTo() {}, addEventListener() {}, requestAnimationFrame(fn) {fn();},
    ResizeObserver:class {constructor(callback) {resize=callback;} observe() {} disconnect() {} }};
  const preview = createPreviewViewport(frame, stage, window);
  load();
  assert.equal(style.height, '1851px');
  assert.equal(document.documentElement.style.overflow, 'hidden');
  preview.update('new document');
  assert.equal(frame.srcdoc, 'new document');
  assert.equal(style.height, '1851px');
  stage.scrollTop = 0; // Navigation can reset the containing stage before frame load.
  load();
  assert.equal(stage.scrollTop, 350);
  frame.contentDocument = {};
  resize();
  assert.equal(style.height, '1851px');
});

test('mailto CTA clicks are forwarded to the host exactly once and other links are never forwarded', () => {
  let load, click;
  const content = { getBoundingClientRect: () => ({height:100}) };
  const listeners = {};
  const document = {documentElement:{style:{}}, body:{style:{}},
    getElementById: () => content, addEventListener(name, fn) { listeners[name] = fn; } };
  const frame = {style:{}, contentDocument:document, addEventListener(name,fn) { if(name==='load') load=fn; }};
  const stage = { scrollTop:0, scrollLeft:0, addEventListener() {} };
  const window = {scrollX:0, scrollY:0, scrollTo() {}, addEventListener() {}, requestAnimationFrame(fn) {fn();},
    ResizeObserver:class {observe() {} disconnect() {}}};
  const forwarded = [];
  createPreviewViewport(frame, stage, window, {onMailto: url => forwarded.push(url)});
  load();
  click = listeners['click'];
  assert.equal(typeof click, 'function', 'a click listener must be registered inside the preview document');
  const anchor = href => ({getAttribute: () => href,
    closest: selector => (href && String(href).toLowerCase().startsWith('mailto:')) ? {getAttribute: () => href} : null});
  const event = target => ({target, preventDefault() { this.defaultPrevented = true; }, defaultPrevented: false});
  // mailto link: intercepted, default prevented, forwarded once with the raw href.
  const mailtoEvent = event(anchor('mailto:Brown@kulon.com?subject=Hi'));
  click(mailtoEvent);
  assert.ok(mailtoEvent.defaultPrevented);
  assert.deepEqual(forwarded, ['mailto:Brown@kulon.com?subject=Hi']);
  // Anchors without mailto (http:, javascript:) are ignored and not blocked.
  for (const href of ['https://kulon.com', 'javascript:alert(1)', '', null]) {
    const other = event(anchor(href));
    click(other);
    assert.equal(other.defaultPrevented, false, href);
  }
  // Nested nodes still resolve the closest mailto anchor.
  const nested = {target: {closest: selector => selector.includes('mailto') ? anchor('mailto:sales@kulon.com') : null}};
  const nestedEvent = {target: nested.target, preventDefault() { this.defaultPrevented = true; }, defaultPrevented: false};
  click(nestedEvent);
  assert.ok(nestedEvent.defaultPrevented);
  assert.deepEqual(forwarded, ['mailto:Brown@kulon.com?subject=Hi', 'mailto:sales@kulon.com']);
  // Missing onMailto must not throw.
  createPreviewViewport(frame, stage, window).update('<p>reload</p>');
  load();
  listeners['click'](event(anchor('mailto:sales@kulon.com')));
});
