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

// Lazy, same-origin P28 scenes. Preserve launchHash and all existing HTML controls.
window.p28Scene=async function(model){
 if(document.getElementById('p45'))return
 const host=document.createElement('dialog')
 host.id='p45'
 host.innerHTML=`<div class="p45frame">
 <div class="p45top"><div><small>P28　 /　 ${model.mode==='city'?'CITY':'CLUB'}</small><strong class="p45caption">Загружаем сцену…</strong></div>
 <button aria-label="Закрыть 3D" id="p45close">×</button></div>
 <div class="p45rail p45row"></div>
 <div class="p45stage"><div class="p45tools"></div>
 <div class="p45cam"><button data-do="left" aria-label="Вращать влево">↶</button><button data-do="right" aria-label="Вращать вправо">↷</button>
 <button data-do="-" aria-label="Отдалить">−</button><button data-do="+" aria-label="Приблизить">+</button></div>
 ${model.mode==='city'?'<button type="button" class="fps46" aria-pressed="false" aria-label="Показывать частоту кадров">FPS</button>':''}
 <select aria-label="Качество 3D" data-quality><option value="auto">Авто</option><option value="0">Эко</option><option value="1">Стандарт</option><option value="2">Высокое</option><option value="3">Ультра</option></select>
 </div><section class="p45panel" aria-live="polite">Вращайте одним пальцем, масштабируйте двумя.</section></div>`
 const quality=host.querySelector('select')
 quality.value=navigator.connection?.saveData?'0':'auto'
 try{const q=localStorage.getItem('p28.quality45');if(['auto','0','1','2','3'].includes(q))quality.value=q}catch{}
 let view,rev=0,stopped=false
 const cleanup=()=>{
  rev++;view?.dispose();view=null
 }
 host.sync=()=>{
  if(stopped||!view||model.mode!=='city')return
  const S=model.read()
  if(model.signature!==JSON.stringify([S.club,S.city.routes,S.city.joint,S.gov]))host.rebuild()
 }
 host.leave=next=>{
  if(stopped)return
  stopped=true;cleanup();host.close();host.remove()
  document.documentElement.classList.remove('in45')
  if(typeof next==='function')next()
 }
 host.fail=()=>{
  cleanup()
  host.querySelector('.p45caption').textContent='3D недоступно'
  host.querySelector('.p45panel').textContent='Закройте панораму, чтобы продолжить в обычном режиме.'
  host.querySelector('.p45stage').innerHTML='<div class="p45alt">P28</div>'
  host.querySelector('.p45rail').replaceChildren()
 }
 host.addEventListener('cancel',e=>{e.preventDefault();host.leave()})
 host.addEventListener('close',()=>host.leave())
 host.querySelector('#p45close').onclick=()=>host.leave()
 host.rebuild=async()=>{
  cleanup()
  const token=rev
  try{
   const Class=model.mode==='city'?(await import('/visual34/city45.js')).City
    :['world','stadium'].includes(model.mode)?(await import('/visual34/worlds47.js')).World
    :(await import('/visual34/rooms45.js')).Room
   if(stopped||rev!==token)return
   view=new Class(host,model);view.init();view.build()
  }catch(e){if(token===rev){console.error('P28 3D',e);host.fail()}}
 }
 quality.onchange=()=>{try{localStorage.setItem('p28.quality45',quality.value)}catch{}host.rebuild()}
 document.body.append(host);document.documentElement.classList.add('in45');host.showModal()
 return host.rebuild()
}
window.closeP28=()=>{const el=document.getElementById('p45');if(el){el.leave();return true}return false}
window.addEventListener('pagehide',()=>window.closeP28())

// Live play keeps the ordinary controls and event handlers in the DOM. Only
// the central surface is rendered by WebGL. Don't load Three for a lobby.
;(()=>{
 if(!['club','index'].includes(document.documentElement.dataset.p30Page))return
 const storeKey='p28.tables46'
 let view=null,state=null,seq=0,mode='',failed=false
 try{mode=localStorage.getItem(storeKey)||''}catch{}
 const supported=new Set(['uno','21','poker','durak','nard','city','mafia'])
 const bot=document.createElement('button')
 bot.type='button';bot.id='mode46'
 bot.innerHTML='<svg width="17" height="19" viewBox="0 0 20 22" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"><path d="M10 1 19 6v10l-9 5-9-5V6zM1 6l9 5 9-5M10 11v10"/></svg><span></span>'
 function paintButton(on,loading=false){
  bot.lastElementChild.textContent=loading?'…':failed?'2D':on?'3D':'2D'
  bot.setAttribute('aria-pressed',String(on))
  bot.setAttribute('aria-label',failed?'3D недоступно. Повторить':on?'Перейти в 2D':'Включить 3D')
  bot.title=bot.getAttribute('aria-label')
 }
 const stop=()=>{seq++;view?.dispose();view=null}
 function fail(){
  failed=true;stop();paintButton(false)
  const msg=document.createElement('span')
  msg.role='status';msg.className='error46'
  msg.textContent='3D недоступно. Игра продолжается в 2D.'
  document.body.append(msg);setTimeout(()=>msg.remove(),3200)
 }
 function desired(){
  if(mode==='2D')return false
  if(mode==='3D')return true
  return !navigator.connection?.saveData&&!document.body.matches('.low,[data-level=eco]')&&!matchMedia('(prefers-reduced-motion: reduce)').matches
 }
 async function refresh(){
  const n=++seq
  if(!state||failed||!desired()){stop();paintButton(false);return}
  if(!view)paintButton(true,true)
  try{
   if(!view){
    const {LiveTable}=await import('/visual34/tables46.js')
    if(n!==seq)return
    view=new LiveTable(fail)
   }
   view.update(state)
   paintButton(true)
  }catch(e){if(n===seq){console.warn('P28 3D',e);fail()}}
 }
 bot.onclick=()=>{
  mode=failed||!desired()?'3D':'2D';failed=false
  try{localStorage.setItem(storeKey,mode)}catch{}
  refresh()
 }
 window.closeTable46=()=>{state=null;stop();bot.remove()}
 window.table46=(room,s,showRole=false)=>{
  if(!supported.has(room)||s?.phase!=='game'||s.paused)return window.closeTable46()
  const uno=room==='uno',host=uno?document.getElementById('deck')?.closest('#table'):document.querySelector('#play '+({nard:'.wood',city:'.board',mafia:'.mafiaGraph46'}[room]||'.felt'))
  if(!host)return window.closeTable46()
  const head=document.querySelector(uno?'main header':'#head .row')
  if(head&&!head.contains(bot))head.append(bot)
  // The renderer never receives the transport, credentials or other players' hands.
  state={host,room,rev:s.rev,remaining:s.deckSize??s.left,top:s.top,prev:s.previous,color:s.color,
   pot:room==='poker'?Object.values(s.bets).reduce((a,b)=>a+b,0):s.stake,
   calm:document.body.matches('.low,[data-level=eco]')||matchMedia('(prefers-reduced-motion: reduce)').matches}
  if(room==='mafia'){
   state.stage=s.stage
   state.seats=s.ps.map(q=>({
    label:q===s.me?'Вы':String(s.names[q]||'').slice(0,8),me:q===s.me,dead:s.dead.includes(q),
    role:s.dead.includes(q)?s.reveal[q]:q===s.me&&showRole?s.role:null,
    votes:s.stage==='day'?Object.entries(s.lynch).filter(([a,b])=>b===q&&!s.dead.includes(a)).length:0
   }))
  }
  refresh()
 }
 window.addEventListener('pagehide',stop)
 window.addEventListener('pageshow',e=>{if(e.persisted&&state)refresh()})
})()

// Casino is a projection of the current modal. Never dispatch a game command.
;(()=>{
 const dialog=document.querySelector('#dialog')
 if(!dialog||document.documentElement.dataset.p30Page!=='club')return
 let active,view,failed=false,revision=0,preference=''
 try{preference=localStorage.getItem('p28.casino47')||''}catch{}
 function stop(){revision++;view?.dispose();view=null}
 function close(){active=null;stop()}
 function fail(){
  failed=true;stop()
  const b=document.getElementById('casinoMode47')
  if(b){b.textContent='3D недоступно · Повторить';b.setAttribute('aria-pressed','false')}
 }
 async function refresh(){
  const b=document.getElementById('casinoMode47')
  if(!active?.host?.isConnected||!dialog.open||!b)return close()
  const on=!failed&&(preference?preference==='3D':!active.calm&&!navigator.connection?.saveData)
  b.setAttribute('aria-pressed',String(on))
  b.textContent=on?'Перейти в 2D':failed?'3D недоступно · Повторить':'Включить 3D'
  b.onclick=()=>{
   preference=on&&!failed?'2D':'3D';failed=false
   try{localStorage.setItem('p28.casino47',preference)}catch{}
   refresh()
  }
  if(!on)return stop()
  const token=++revision
  try{
   if(!view){
    const {Casino47}=await import('/visual34/casino47.js')
    if(token!==revision||!active?.host?.isConnected||!dialog.open)return
    view=new Casino47(fail)
   }
   view.update(active)
  }catch{if(token===revision)fail()}
 }
 window.casino47=data=>{
  if(active?.host!==data.host)close()
  active=data;refresh()
 }
 new MutationObserver(()=>{if(active&&!active.host.isConnected)close()}).observe(dialog,{childList:true})
 dialog.addEventListener('close',()=>{if(!dialog.open)close()})
 window.addEventListener('pagehide',stop)
 window.addEventListener('pageshow',e=>{if(e.persisted&&active)refresh()})
})()

// Home opens on a light poster until the player requests the interactive view.
;(()=>{
 if(document.documentElement.dataset.p30Page!=='club')return
 let host,scene,sequence=0,mode='2D'
 try{mode=localStorage.getItem('p28.foyer47')||mode}catch{}
 function stop(){
  sequence++
  scene?.dispose();scene=null
  if(host){host.open=false;host.classList.remove('interactive47')}
 }
 window.closeFoyer47=()=>{stop();host=null}
 window.foyer47=element=>{
  stop()
  host=element
  const toggle=host.querySelector('#mode47')
  function label(on,loading=false,error=false){
   toggle.setAttribute('aria-pressed',String(on))
   toggle.setAttribute('aria-label',error?'3D недоступно. Повторить':on?'Перейти в 2D':'Включить 3D')
   toggle.textContent=loading?'…':on?'2D':'3D'
  }
  element.fail=()=>{
   if(host!==element)return
   stop();label(false,false,true)
   tell('3D недоступно. Меню клуба работает в 2D.')
  }
  element.rebuild=async()=>{
   if(host!==element)return
   stop()
   const id=sequence
   if(mode!=='3D')return label(false)
   label(true,true)
   let quality='auto'
   try{quality=localStorage.getItem('p28.quality45')||quality}catch{}
   if(!['0','1','2','3','auto'].includes(quality))quality='auto'
   try{
    const {Foyer}=await import('/visual34/foyer47.js')
    if(id!==sequence||!element.isConnected)return
    element.open=true
    scene=new Foyer(element,{mode:'foyer',quality,enter:()=>club45()})
    scene.init();scene.build()
    element.classList.add('interactive47')
    label(true)
   }catch{if(id===sequence)element.fail()}
  }
  toggle.onclick=()=>{
   mode=toggle.getAttribute('aria-pressed')==='true'?'2D':'3D'
   try{localStorage.setItem('p28.foyer47',mode)}catch{}
   element.rebuild()
  }
  element.rebuild()
 }
 window.addEventListener('pagehide',stop)
 window.addEventListener('pageshow',e=>{if(e.persisted&&host?.isConnected)host.rebuild()})
})()
