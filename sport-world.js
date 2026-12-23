// Stadium projection and non-monetary club competitions.
let arena36=null,request36=0,arenaBusy36=false,period36='week',sound36=false
try{sound36=localStorage.getItem('sound36.'+room10)==='on'}catch{}
let audio36
function chime36(){
 if(!sound36)return
 try{
  audio36??=new (window.AudioContext||window.webkitAudioContext)()
  audio36.resume()
  for(const [i,hz] of [587,880].entries()){
   const o=audio36.createOscillator(),v=audio36.createGain(),t=audio36.currentTime+i*.09
   o.frequency.value=hz;o.connect(v);v.connect(audio36.destination)
   v.gain.setValueAtTime(.035,t);v.gain.exponentialRampToValueAtTime(.0001,t+.22);o.start(t);o.stop(t+.24)
  }
 }catch{}
}
function pitch36(d){
 const x=d.match,id='p'+Number(x.id),pts=[]
 // Project a 105 x 68 pitch from a raised sideline camera. Only formation slots, no tracking feed.
 function project(a,b,z=0){
  const k=230/(230+68-b)
  return [180+(a-52.5)*3.04*k,27+(b*1.78-z*3.2)*k]
 }
 function line(a,b,c,e){return `<path d="M${project(a,b)}L${project(c,e)}"/>`}
 function quad(a,b,c,e){return `M${project(a,b)}L${project(c,b)}L${project(c,e)}L${project(a,e)}Z`}
 function ring(a,b,r){return 'M'+Array.from({length:49},(_,i)=>project(a+r*Math.cos(i*Math.PI/24),b+r*Math.sin(i*Math.PI/24))).join('L')}
 const boxes=[0,105].map((a,i)=>{
  const sign=i?-1:1
  return `<path d="${quad(a,14,a+16.5*sign,54)}${quad(a,25,a+5.5*sign,43)}"/><path d="M${project(a,30)}L${project(a,30,3)}L${project(a,38,3)}L${project(a,38)}L${project(a-2*sign,38)}L${project(a-2*sign,30)}Z" fill="#ffffff38" stroke-width="1.6"/>`
 }).join('')
 for(const [side,team] of (d.teams||[]).entries()){
  const players=(d.players||[]).filter(p=>p.teamId===team.id&&p.startXI&&p.grid)
  const rows={}
  for(const p of players){
   const [r,k]=String(p.grid).split(':').map(Number)
   if(r>0&&k>0)(rows[r]??=[]).push({...p,k})
  }
  const lines=Object.values(rows)
  lines.forEach((row,i)=>row.sort((a,b)=>a.k-b.k).forEach((p,j)=>{
   const a=5+41*i/Math.max(1,lines.length-1),b=68*(j+1)/(row.length+1)
   const [u,v]=project(side?105-a:a,side?68-b:b)
   pts.push({u,v,side,number:p.number,name:p.playerName})
  }))
 }
 const players=pts.sort((a,b)=>a.v-b.v).map(({u,v,side,number,name})=>`<g transform="translate(${u},${v})"><title>${esc(name)}</title><ellipse rx="9" ry="3" cx="3" fill="#06292470"/><circle cy="-7" r="8" fill="${side?'#aabaff':'#f1ffad'}" stroke="#092d32"/><text y="-4" text-anchor="middle" fill="#102535" font-size="8" font-weight="850">${esc(number||'·')}</text></g>`).join('')
 const latest=d.events?.at(-1)
 return `<section class="field36"><svg viewBox="0 0 360 172" role="img" aria-label="Поле · ${pts.length?'стартовая расстановка':'составы не опубликованы'}">
 <defs><linearGradient id="${id}" x2="0" y2="1"><stop stop-color="#148361"/><stop offset="1" stop-color="#36c180"/></linearGradient></defs>
 <path d="M36 9H324L370 167H-10Z" fill="#144f4b" stroke="#53e8af" stroke-width="1"/>
 <path d="M24 13H336M14 161H346" stroke="#a2fbce" stroke-width="4" stroke-dasharray="2 5" opacity=".55"/>
 <path d="${quad(0,0,105,68)}" fill="url(#${id})"/>
 ${Array.from({length:6},(_,j)=>`<path fill="#ffffff0f" d="${quad(j*17.5,0,j*17.5+8.75,68)}"/>`).join('')}
 <g stroke="#d4ffe5" stroke-width="1" fill="none"><path d="${quad(0,0,105,68)}${ring(52.5,34,9.15)}"/>${line(52.5,0,52.5,68)}${boxes}</g>${players}</svg>
 <small>${pts.length?'Стартовая расстановка · '+pts.length+' игроков':'Стартовая расстановка недоступна'}</small>
 ${latest?`<div class="last36"><b>${time9(latest)} ${mark9(latest)}</b> ${esc(latest.player?.name||'')}</div>`:''}</section>`
}
function highlight36(x){
 if(!x)return ''
 const [m,score]=status11(x)
 return `<button class="feature36" data-a="detail:${x.id}"><span class="between"><b>${x.s==='Live'?'● LIVE':'БЛИЖАЙШИЙ МАТЧ'}</b><small>${esc(leagues[x.l])} · ${esc(m)}</small></span><span class="versus36"><span>${crest22(x.h)}${esc(x.h)}</span><strong>${esc(score)}</strong><span>${crest22(x.a)}${esc(x.a)}</span></span><span class="stripe36"></span></button>`
}
function risk36(legs,size,amount){
 const rows=[]
 for(let misses=0;misses<=legs.length;misses++){
  const pays=[]
  for(let m=0;m<2**legs.length;m++){
   if(m.toString(2).split('1').length-1!==misses)continue
   pays.push(net37(calculate22(legs.map((l,i)=>({...l,r:m&(1<<i)?-1:1})),size,amount).pay,amount))
  }
  const lo=Math.min(...pays),hi=Math.max(...pays)
  rows.push(`<div class="between"><small>Мимо · ${misses}</small><b class="${hi<0?'loss':lo>=0?'win':''}">${profit(lo)}${lo===hi?'':' … '+profit(hi)}</b></div>`)
 }
 return `<details><summary>Чистый итог по числу ошибок</summary>${rows.join('')}<small>Без возвратов. Диапазон зависит от того, какие исходы не прошли.</small></details>`
}
function watch36(list){
 const active=list.filter(x=>x.pay==null)
 if(!active.length)return ''
 const games=new Map()
 for(const x of active)for(const l of x.legs){
  if(l.r!=null)continue
  if(!games.has(l.id))games.set(l.id,{l,items:[]})
  games.get(l.id).items.push([x,l])
 }
 return `<div class="track36">${Array.from(games.values()).map(({l,items})=>`<button data-a="track:${l.id}"><span class="between"><b>${esc(l.title)}</b><strong>${l.current?.join(':')||'—'}</strong></span>${items.map(([x,v])=>`<small class="${v.project===1?'win':v.project===-1?'loss':''}">№${x.id} · ${esc(v.label)} · ${esc(v.hint||'Нет свежих данных')}</small>`).join('')}</button>`).join('')}</div>`
}
function exit36(x){
 if(!x.offer||mode!=='mine')return ''
 return `<div class="exit36">${btn('cash10:'+x.id+':'+x.offer,'Закрыть за '+money(paid37(x.offer,x.stake)),'primary')}
 ${x.quotes?`<details><summary>Закрыть часть купона</summary><small>Один раз. Остаток остаётся в игре, закрытая часть получит отдельный номер. В цене учтена скидка 8%.</small>${Object.entries(x.quotes).filter(([,v])=>v).map(([pct,v])=>btn('piece:'+x.id+':'+pct,pct+'% · получить '+money(paid37(v,Math.floor(x.stake*pct/100))))).join('')}</details>`:''}</div>`
}
async function metrics36(period){
 if(arenaBusy36)return
 period36=period
 const token=++request36
 cur9=null;gen9++
 show('Аналитика','<p>Считаем результаты…</p>')
 try{
  const d=await req10({period})
  if(token!==request36||!sheet.open)return
  const head='<div class="scroll">'+Object.entries({day:'Сегодня',week:'Неделя',month:'30 дней',all:'Всё время'}).map(([k,v])=>btn('metrics:'+k,v,k===period?'on':'')).join('')+'</div>'
  if(!d.records.length)return show('Аналитика',head+blank9)
  const total=d.records[0],lo=Math.min(...d.series),hi=Math.max(...d.series)
  const path=d.series.map((v,i)=>[i*300/Math.max(1,d.series.length-1),72-66*(v-lo)/(hi-lo||1)].join(',')).join(' ')
  show('Аналитика',head+`<article><small>Чистый результат · ${total.count} расчётов</small><h2 class="${total.net<0?'loss':'win'}">${profit(total.net)}</h2>
  <svg width="100%" viewBox="0 0 300 80"><polyline points="${path}" stroke="#79f8cb" stroke-width="2" fill="none"/></svg>
  <small>Последние 200 точек · по дате расчёта</small>
  ${[['Сумма ставок',money(total.stake)],['ROI',(100*total.net/total.stake).toFixed(1)+'%'],['С прибылью',(100*total.won/total.count).toFixed(1)+'%'],['Средний коэффициент исхода',d.mean??'—'],['Максимальная просадка',money(d.draw)]].map(([a,b])=>`<p class="between"><span>${a}</span><b>${b}</b></p>`).join('')}</article>
  ${Object.entries({fund:'Источник',type:'Формат',league:'Турнир'}).map(([k,v])=>'<h3>'+v+'</h3>'+d.records.filter(x=>x.group===k).sort((a,b)=>b.net-a.net).map(x=>`<p class="between"><span>${esc(x.name)} · ${x.count}</span><b class="${x.net<0?'loss':'win'}">${profit(x.net)}</b></p>`).join('')).join('')}
  <small>После частичного закрытия каждая часть считается отдельно. Общая сумма ставки сохраняется.</small>`)
 }catch(e){if(token===request36&&sheet.open)show('Аналитика',esc(e.message))}
}
function mix36(id){
 const x=line.find(g=>g.id===id)
 if(!x)return say('Обновите линию')
 const groups={'1X2':'Победитель',BTS:'Обе забьют',Total:'Тотал',Handicap:'Фора',HomeTeamTotal:'Голы хозяев',AwayTeamTotal:'Голы гостей'}
 const opts=Object.entries(groups).map(([k,n])=>{
  const choices=Object.keys(x.o).filter(m=>markets[m]?.[0]===k)
  return choices.length?`<label>${n}<select class="mix36"><option value="">Не выбирать</option>${choices.map(m=>`<option value="${m}">${esc(markets[m][1])}</option>`).join('')}</select></label>`:''
 }).join('')
 cur9=null;gen9++
 show('Сценарий матча',`<h3>${esc(x.h)} — ${esc(x.a)}</h3><p>Объедини 2–4 события без ставки. Это прогноз на точность, без выплаты и списаний. Результат появится в Кубке.</p>${opts}<button class="primary" data-a="mixsave:${id}:${x.t}">Сохранить прогноз</button>`)
}
function ranking47(d){
 if(!d.players.length)return ''
 const peak=Math.max(1,...d.players.map(p=>p.total))
 return `<section class="ranking47"><h3>Турнирная таблица</h3>
 <ol>${d.players.map(p=>`<li ${p.id===d.u?'aria-current="true"':''}><div class="between"><span>${esc(p.name)}${p.id===d.u?' · вы':''}</span><b>${p.total} оч.</b></div>
 <div aria-hidden="true"><i style="width:${100*p.total/peak}%"></i></div></li>`).join('')}</ol></section>`
}
async function cup36(payload={arena:'view'}){
 if(arenaBusy36)return
 arenaBusy36=true;cur9=null;gen9++
 if(!sheet.open)show('Кубок клуба','<p>Загружаем игры…</p>')
 const token=++request36
 try{
  const d=await req10(payload)
  if(token!==request36||!sheet.open)return
  arena36=d
  const me=d.players.find(x=>x.id===d.u)
  const other=id=>d.players.find(p=>p.id===id)
  const finished=d.games.length&&d.games.every(g=>g.ft)
  const rules=`<details><summary>Как начисляются очки</summary><p>Точный счёт даёт 5 очков, верная разница — 3, исход — 2. Засчитывается лучший ответ. Отмена или отсутствие данных 48 часов даёт 0. Прогнозы друзей скрыты до начала соответствующего матча.</p><p>В сетке играют первые 8 участников. При равенстве очков в раунде решают точные прогнозы, затем время регистрации. Остальные участвуют в общем зачёте. Дуэль начинается после взаимного вызова.</p></details>`
  const roster=d.people.map((p,i)=>{
   const rival=other(p.id)
   const caption=p.sent&&p.received&&rival&&me?'Дуэль · '+me.total+' : '+rival.total:p.sent?'Вызов отправлен':p.received?'Принять вызов':'Вызвать'
   return `<div class="between"><span>${esc(p.name)}</span>${btn('duel:'+i,caption,'',!d.can||!me||p.sent)}</div>`
  }).join('')
  const form=d.games.map((x,i)=>`<article><div class="between"><small>№${i+1} · ${date(x.t)}</small><b>${x.ft?x.ft.join(':')||'Возврат':'—'}</b></div>
  <div class="score36"><span>${esc(x.h)}</span>${[0,1].map(j=>`<input aria-label="Матч ${i+1}, ${j?'гости':'хозяева'}" inputmode="numeric" min="0" max="30" type="number" value="${me?.picks[i]?.[j]??''}" ${d.can?'':'disabled'}>`).join('')}<span>${esc(x.a)}</span></div></article>`).join('')
  show('Кубок клуба',`<div class="scroll">${btn('cup','Эта неделя',payload.previous?'':'on')}${btn('cup:previous','Прошлая',payload.previous?'on':'')}</div>
  <section class="cup36"><span class="kicker36">ПЯТЬ МАТЧЕЙ · ДО 25 ОЧКОВ</span><h2>${finished&&d.players.length?'Победитель · '+esc(d.players[0].name):'Прогнозы друзей'}</h2>
  <small>Без взносов · ${d.players.length} участников${d.can?' · до '+date(d.games[0].t-60)+' МСК':''}</small>${d.sponsors.length?'<p>Спонсоры · '+d.sponsors.map(esc).join(', ')+'</p>':''}</section>
  ${ranking47(d)}
  ${rules}
  ${d.mixes.length?'<h3>Мои сценарии</h3>'+d.mixes.map(x=>`<article><b>${esc(x.h)} — ${esc(x.a)} · ${x.ft?x.ft.join(':')||'Отмена':'В игре'}</b><p>${x.legs.map(([n,v])=>esc(n)+' '+(v==null?'':v===1?'✓':v===-1?'×':'↩')).join(' · ')}</p></article>`).join(''):''}
  ${d.players.map((p,i)=>`<details><summary>${i+1}. ${esc(p.name)} · ${p.total} оч.${finished&&i===0?' · Знаток тура':''}</summary><p>${p.picks.map((v,j)=>'№'+(j+1)+' '+(v?v.join(':'):'скрыт')).join(' · ')}</p></details>`).join('')}
  ${form||'<p>Нет пятёрки матчей этой недели. Для открытия нужны пять предстоящих встреч со свежими данными и запасом 30 минут до старта.</p>'}
  ${d.can?btn('submit36',me?'Обновить прогнозы':'Вступить в Кубок','primary'):''}
  ${roster?'<h3>Дуэли</h3>'+roster:''}
  ${d.bracket.map(r=>`<h3>${({4:'Четвертьфинал',2:'Полуфинал',1:'Финал'})[r.pairs.length]} · №${r.start}–${r.end}</h3>${r.pairs.map(([a,x,b,y,w])=>`<article>${esc(a)} ${b?x+' : '+y+' '+esc(b):'· без соперника'}${w?'<p class="win">Проходит · '+esc(w)+'</p>':''}</article>`).join('')}`).join('')}`)
  if(['predict','mix','duel'].includes(payload.arena))say(payload.arena==='duel'?'Вызов принят системой':'Прогноз сохранён')
 }catch(e){say(e.message);if(payload.arena==='view'&&sheet.open)show('Кубок',esc(e.message))}
 finally{arenaBusy36=false}
}
function action36(op,v,m){
 if(op==='track')centerClick9('detail',v)
 else if(op==='cup')cup36({arena:'view',previous:v==='previous'})
 else if(op==='metrics')metrics36(v||period36)
 else if(op==='sound36'){sound36=!sound36;try{localStorage.setItem('sound36.'+room10,sound36?'on':'off')}catch{};chime36();render()}
 else if(op==='mix')mix36(+v)
 else if(op==='mixsave')cup36({arena:'mix',event:+v,start:+m,markets:[...sheet.querySelectorAll('.mix36')].map(e=>+e.value).filter(Boolean)})
 else if(op==='submit36'||op==='duel'){
  const d=arena36,base={week:d.w,ids:d.games.map(g=>g.id)}
  if(op==='duel')cup36({...base,arena:'duel',peer:d.people[+v].id})
  else{
   const scores=[...sheet.querySelectorAll('.score36')].map(r=>[...r.querySelectorAll('input')].map(e=>e.valueAsNumber))
   if(scores.length!==5||scores.flat().some(v=>!Number.isInteger(v)||v<0||v>30))say('Заполни все пять счетов · от 0 до 30')
   else cup36({...base,arena:'predict',scores})
  }
 }else if(op==='piece'){
  const x=stats.mine.find(i=>i.id===+v)
  if(x?.quotes?.[m])close10(v,x.quotes[m],+m,x.stake)
 }else return false
 return true
}
sheet.addEventListener('close',()=>request36++)
