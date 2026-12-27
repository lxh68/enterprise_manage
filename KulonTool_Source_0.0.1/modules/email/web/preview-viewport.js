// Only the preview stage scrolls. Resizing the sandboxed frame keeps editor focus intact.
export function keepScrollPosition(stage, window, work) {
  const left = stage.scrollLeft, top = stage.scrollTop;
  const x = window.scrollX, y = window.scrollY;
  work();
  stage.scrollLeft = left; stage.scrollTop = top;
  window.scrollTo(x, y);
}

export function createPreviewViewport(frame, stage, window = globalThis.window, options = {}) {
  let observer;
  let pendingPosition;
  let userRevision = 0;
  const userScroll = () => { pendingPosition = undefined; userRevision += 1; };
  for (const name of ['wheel', 'pointerdown']) window.addEventListener(name, userScroll, {passive:true});
  frame.addEventListener('load', () => {
    observer?.disconnect();
    const document = frame.contentDocument;
    const content = document?.getElementById('preview-content');
    if (!content) return;
    // The sandboxed preview frame must not navigate to external protocols such as
    // mailto:, so CTA clicks are intercepted here and handed to the host instead.
    document.addEventListener('click', event => {
      const anchor = event.target?.closest?.('a[href^="mailto:" i]');
      if (!anchor) return;
      event.preventDefault();
      const href = anchor.getAttribute('href') || '';
      if (typeof options.onMailto === 'function') options.onMailto(href);
    });
    document.documentElement.style.overflow = 'hidden';
    document.body.style.cssText = 'margin:0;overflow:hidden;';
    const resize = () => {
      if (frame.contentDocument !== document) return;
      const height = Math.max(1, Math.ceil(content.getBoundingClientRect().height));
      if (frame.style.height === `${height}px`) return;
      keepScrollPosition(stage, window, () => { frame.style.height = `${height}px`; });
    };
    document.addEventListener('load', resize, true);
    if (window.ResizeObserver) {
      observer = new window.ResizeObserver(resize);
      observer.observe(content);
    }
    document.fonts?.ready.then(resize);
    resize();
    if (pendingPosition) {
      const saved = pendingPosition;
      pendingPosition = undefined;
      const restore = () => {
        if (frame.contentDocument !== document || saved.userRevision !== userRevision) return;
        stage.scrollLeft = saved.left; stage.scrollTop = saved.top;
        window.scrollTo(saved.x, saved.y);
      };
      restore();
      window.requestAnimationFrame(() => {
        restore(); window.requestAnimationFrame(restore);
      });
    }
  });
  return {
    update(html) {
      observer?.disconnect();
      pendingPosition ??= {left:stage.scrollLeft, top:stage.scrollTop, x:window.scrollX, y:window.scrollY, userRevision};
      // Keep the old height until the new document is measured; avoid collapsing the stage.
      frame.srcdoc = html;
    },
  };
}
