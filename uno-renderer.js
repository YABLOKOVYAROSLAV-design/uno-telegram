/* P31 visual-only UNO presentation. Authoritative state and RPC stay in index.html. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const MAX_FLIGHTS = 8;
  let revision = null, layer = null, timer = 0, signature = '';

  function cancel() {
    clearTimeout(timer);
    layer?.getAnimations?.({subtree:true})?.forEach(a => a.cancel());
    layer?.remove();
    layer = null;
  }

  function turn(state, colors, inks) {
    if (revision !== state.rev) { cancel(); revision = state.rev; }
    const bar = byId('p31-turnbar');
    if (!bar) return;
    const visible = state.phase === 'game' && (state.players.includes(state.me) || state.watching);
    bar.hidden = !visible;
    if (!visible) { signature = ''; return; }
    const current = state.paused ? 'Пауза' : state.turn === state.me ? 'Твой ход' : 'Ходит ' + (state.names[state.turn] || 'игрок');
    const ink = inks[state.color] || '#aab6c8';
    const color = colors[state.color] || '—';
    const penalty = state.penalty ? 'Штраф +' + state.penalty + ' · осталось ' + (state.remaining ?? state.penalty) : '';
    const key = JSON.stringify([current, color, penalty, state.direction, state.confirmEnd]);
    if (key === signature) return;
    signature = key;
    byId('p31-current').textContent = state.confirmEnd ? 'Подтверждение выхода' : current;
    byId('p31-color').textContent = color;
    byId('p31-color').style.setProperty('--swatch', ink);
    const dir = byId('p31-direction');
    dir.textContent = state.direction === -1 ? '↶' : '↻';
    dir.setAttribute('aria-label', state.direction === -1 ? 'Обратное направление' : 'Прямое направление');
    const pay = byId('p31-penalty');
    pay.textContent = penalty;
    pay.hidden = !penalty;
    bar.dataset.mine = String(state.turn === state.me && !state.paused);
  }

  function rect(el) {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return r.width && r.height ? {left:r.left, top:r.top, width:r.width, height:r.height} : null;
  }

  function seatFor(id) {
    return [...document.querySelectorAll('[data-player],[data-finished]')].find(
      e => e.dataset.player === id || e.dataset.finished === id);
  }

  // Capture before the authoritative DOM is replaced; duplicate cards retain distinct indices.
  function capture(old, events) {
    const sources = new Map(), hand = byId('hand');
    if (!old || !hand) return {sources};
    const used = new Set();
    for (const e of events) {
      if (e.op !== 'play' && e.op !== 'draw') continue;
      if (e.op === 'play' && e.p === old.me) {
        sources.set(e.id,(e.cards || []).map(code => {
          const i = old.hand.findIndex((c,j) => c === code && !used.has(j));
          if (i >= 0) used.add(i);
          return rect(hand.querySelector('[data-idx="'+i+'"]')) || rect(hand);
        }));
      } else sources.set(e.id,[rect(e.op === 'draw' ? byId('deck') : seatFor(e.p))]);
    }
    return {sources, oldTop:old.top};
  }

  function tileAt(factory, code, target, z) {
    const n = factory(code);
    n.classList.add('p31-flight');
    n.tabIndex = -1;
    n.setAttribute('aria-hidden','true');
    Object.assign(n.style, {
      left: target.left + 'px', top: target.top + 'px',
      width: target.width + 'px', height: target.height + 'px', zIndex: z
    });
    layer.append(n);
    return n;
  }

  function animate(events, state, origins, factories, enabled) {
    if (!enabled || document.hidden || motion.matches || state.phase !== 'game' ||
        !Element.prototype.animate) return;
    const involved = events.filter(e => (e.op === 'play' && e.cards?.length) || e.op === 'draw');
    if (!involved.length) return;
    cancel();
    const pile = rect(byId('pile')?.lastElementChild), deck = rect(byId('deck'));
    if (!pile || !deck) return;
    const items = involved.flatMap(e => (e.op === 'play' ? e.cards : [null]).map((code,index) => ({e,code,index}))).slice(-MAX_FLIGHTS);
    layer = document.createElement('div');
    layer.id = 'p31-flight-layer';
    layer.setAttribute('aria-hidden','true');
    layer.inert = true;
    document.body.append(layer);
    const last = items.at(-1), allPlays = items.every(item => item.e.op === 'play');
    // Only the visual overlay briefly covers the authoritative top card. New revision,
    // resize, scroll or reduction of motion removes it, revealing the true pile immediately.
    if (allPlays && last.code === state.top && last.e.id === state.rev && origins?.oldTop)
      tileAt(factories.card, origins.oldTop, pile, 0);
    let delay = 0;
    for (const [i,{e,code,index}] of items.entries()) {
      const own = e.p === state.me;
      const seat = rect(seatFor(e.p)) || pile;
      const source = origins?.sources?.get(e.id);
      const from = e.op === 'play' ? (source?.[index] || source?.[0] || seat) : (source?.[0] || deck);
      const fresh = own && e.op === 'draw' && Number.isInteger(e.slot) && byId('hand')?.querySelector('[data-idx="'+e.slot+'"]');
      const to = e.op === 'play' ? pile : (rect(fresh) || (own ? rect(byId('hand')) : seat));
      if (!from || !to) continue;
      const target = e.op === 'play' ? to : {left:to.left+to.width/2-22,top:to.top+to.height/2-30,width:44,height:60};
      const n = tileAt(e.op === 'play' ? factories.card : factories.back,code,target,i+1);
      const dx = from.left+from.width/2-target.left-target.width/2;
      const dy = from.top+from.height/2-target.top-target.height/2;
      n.animate([
        {opacity:0,transform:'perspective(520px) translate('+dx+'px,'+dy+'px) rotateY(-42deg) scale(.8)'},
        {opacity:1,offset:.12},
        {opacity:1,offset:.56,transform:'perspective(520px) translate('+(dx*.44)+'px,'+(dy*.44-16)+'px) rotateY(17deg) rotateX(10deg)'},
        {opacity:e.op==='play'?1:0,transform:'none'}
      ],{duration:245,delay,fill:'both',easing:'cubic-bezier(.22,.62,.32,1)'});
      delay += 95;
    }
    timer = setTimeout(cancel,delay+250);
  }
  window.addEventListener('resize',cancel,{passive:true});
  // Scroll of the actual page invalidates fixed coordinates, not horizontal hand navigation.
  window.addEventListener('scroll',cancel,{passive:true});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)cancel()});
  motion.addEventListener?.('change',()=>{if(motion.matches)cancel()});
  window.UnoRenderer = Object.freeze({turn,capture,animate,cancel});
})();
