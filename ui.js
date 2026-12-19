/* P30 viewport and status accessibility. No requests, game commands or storage. */
(() => {
  const root = document.documentElement;
  const viewport = window.visualViewport;
  let frame = 0;
  function adjustViewport() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      if (!viewport) return;
      root.style.setProperty('--p30-visual-height', viewport.height + 'px');
      const field = document.activeElement;
      if (!field?.matches('input:not([type=range]):not([type=checkbox]),textarea,select')) return;
      const rect = field.getBoundingClientRect();
      if (rect.bottom > viewport.offsetTop + viewport.height - 16 || rect.top < viewport.offsetTop + 12) {
        field.scrollIntoView({block: 'nearest', inline: 'nearest', behavior: 'instant'});
      }
    });
  }
  viewport?.addEventListener('resize', adjustViewport, {passive: true});
  document.addEventListener('focusin', adjustViewport, {passive: true});
  adjustViewport();
  for (const id of ['notice', 'note', 'toast', 'err', 'state']) {
    const node = document.getElementById(id);
    if (node && !node.hasAttribute('role')) node.setAttribute('role', 'status');
  }
})();
