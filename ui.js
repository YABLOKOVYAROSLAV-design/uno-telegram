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


/* Icons for the sport and management tabs. No third-party requests. */
window.navIcon34 = key => {
 const paths={
  ball:'M12 2a10 10 0 1 1-.01 0M12 7l5 4-2 5H9l-2-5zM12 2v5M7 11l-5-1m15 1 5-1M9 16l-3 4m9-4 3 4',
  live:'M2 12h5l3-8 4 16 3-8h5',
  slip:'M5 3l3 2 4-2 4 2 3-2v18l-3-2-4 2-4-2-3 2zM9 10h6m-6 4h4',
  rank:'M3 20V10h6v10zm6 0V4h6v16zm6 0v-7h6v7z',
  user:'M8 8a4 4 0 1 1 8 0 4 4 0 1 1-8 0M4 21q0-6 8-6t8 6',
  players:'M4 20v-1a6 6 0 0 1 12 0v1M6 7a4 4 0 1 1 8 0 4 4 0 1 1-8 0M17 4q5 3 0 6m1 4q3 1 3 6',
  tables:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  economy:'M2 7h20v13H2zM4 7V5l14-3v5m4 5h-6v4h6',
  service:'M4 6h6m4 0h6M4 18h10m4 0h2M4 12h2m4 0h10M10 4v4m-4 2v4m8 2v4'
 };
 return paths[key]?'<svg aria-hidden="true" width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.7"><path d="'+paths[key]+'"/></svg>':'';
};
