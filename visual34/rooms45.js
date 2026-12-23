import {World,T,esc,fmt,button as b,TAU} from './orbit45.js'

const brass=0xda994c,ivory=0xffecd0,glow='!#ffda88',wood=0x5e382c,night=0x121e32
const rooms={hall:'Турнир дня',poker:'Покер',21:'21 очко',durak:'Дурак',uno:'Уно',nard:'Нарды',city:'Кварталы',mafia:'Мафия',casino:'Казино'}
const red=new Set([1,3,5,7,9,12,14,16,18,19,21,23,25,27,30,32,34,36])
const order=[0,32,15,19,4,21,2,25,17,34,6,27,13,36,11,30,8,23,10,5,24,16,33,1,20,14,31,9,22,18,29,7,28,12,35,3,26]
export class Room extends World{
 build(){
  this.mode=this.model.mode
  this.key=this.model.selection||'hall'
  this.host.querySelector('.p45tools').replaceChildren()
  this.rail.replaceChildren();this.panel.replaceChildren()
  this.rot=.15;this.tilt=.28;this.min=3;this.max=24
  if(this.mode==='stadium')this.stadium()
  else{
   this.lounge()
   if(this.mode==='office')this.office()
   else if(this.mode==='market')this.market()
   else this.club()
  }
  this.run()
  if(this.refresh)this.timer=setInterval(()=>{if(!document.hidden&&!this.dead)this.refresh()},1800)
 }
 dispose(){clearInterval(this.timer);super.dispose()}
 lounge(){
  // Warm interior, river and skyline. Long glass walls keep orbit views open.
  this.cyl(0,-.23,0,34,.45,34,0x211c29)
  for(let i=0;i<27;i++)this.box(0,.01,i*.66-8.6,22,.031,.644,i%2?0x553832:0x49302e)
  for(let i=0;i<46;i++){
   const a=i/46*TAU,s=Math.sin(a),c=Math.cos(a),r=24+(i%6)*1.32
   const h=3+((i*3+13)%7)*1.87
   this.box(s*r,h/2-3,c*r,2.7,h,2.6,i%2?0x203750:0x3e5770,a)
   for(let j=0;j<h-1;j++){
    this.box(s*r,j-2.23,c*r,2.76,.14,2.67,(i+j*7)%4===1?glow:0x5c99bc,a)
   }
  }
  for(const s of [-1,1]){
   for(let i=-3;i<=3;i++){
    this.box(i*3.3,4,s*8.74,.17,9,.2,night)
    this.box(s*10.4,4,i*3,.17,9,.2,night)
   }
   for(const y of [.5,6.6,7.1])this.box(0,y,s*8.77,21,.14,.12,y===6.6?glow:brass)
  }
  for(const s of [-1,1]){
   for(let i=0;i<13;i++)this.box(s*(5.2+i*.32),3.7,-8.6,.24,7.4,.4,i%4?wood:brass)
   this.cyl(s*4.28,.6,-3.15,.85,1.22,.85,night)
   this.cyl(s*4.28,1.23,-3.15,1.3,.09,1.3,brass)
   this.cyl(s*4.28,1.84,-3.15,.09,1.32,.09,brass)
   this.shape('fir',s*4.28,2.69,-3.15,1.35,.96,1.35,glow)
  }
  for(let i=0;i<27;i++){
   const a=i*TAU/27,h=.6+.6*Math.sin(a*4)
   this.cyl(Math.sin(a)*2,6.15+h*.28,Math.cos(a)*2,.1,.86+h,.1,i%3?glow:brass)
  }
  this.shape('ring',0,6.6,0,4,.9,4,brass)
 }
 chip(x,z,n,c){
  for(let j=0;j<n;j++){
   this.cyl(x,1.39+j*.084,z,.48,.081,.48,c)
   if(!(j%3))this.cyl(x,1.43+j*.084,z,.481,.019,.481,ivory)
  }
  this.shape('ring',x,1.35+n*.084,z,.365,.4,.365,ivory)
 }
 club(){
  const k=this.key
  const casino=k==='casino'
  this.rail.innerHTML=['hall','poker','21','durak','uno','nard','city','mafia','casino'].map(v=>b(v,rooms[v],k===v)).join('')
  this.rail.querySelector('[aria-pressed=true]').scrollIntoView({block:'nearest',inline:'center'})
  this.caption.textContent=rooms[k]
  this.furnish(k)
  this.sign('P28   /   '+rooms[k],0,4.53,-8.53,5.1,1.02)
  this.rot=.12;this.tilt=casino?.84:k==='hall'?.26:.55
  this.jump(0,k==='hall'?2:1.55,0,11.8,true)
  this.refresh=()=>{
   const state=this.model.read(),table=state.tables[k],t=state.tour
   let msg=k==='hall'?(t?.settled?'Итоги турнира':t?.open?'Турнир идёт до 23:00 МСК':'Турнир с 20:00 до 23:00 МСК'):table?.n?`${table.phase==='game'?'Игра идёт':'За столом'} · ${table.n}`:'Выберите стол'
   let links=k==='hall'?(t?.rows?b('tour','Рейтинг',true):'')+b('poker','Покер')+b('uno','Уно')+b('durak','Дурак')+b('21','21')+b('city45','Город'):b('play','К столу',true)+b('hall','К турниру')
   if(casino){
    msg='Рулетка без ставок'+(this.result?' · '+this.result:'')
    const jp=state.casino?.jackpot
    links=b('spin','Вращать',true)+b('play','Игровые автоматы')+b('hall','К турниру')
    if(jp)msg+=' · Джекпот '+fmt(jp.pot)+' ₽'
   }
   this.display(msg,links)
  }
  this.refresh()
 }
 furnish(k){
  const casino=k==='casino'
  const felt={poker:0x742741,21:0x16604d,uno:0x22557f,mafia:0x443354,casino:0x184e46,city:0x275367}[k]||0x085846
  for(const a of [-1,1]){
   this.cyl(a*1.6,.56,0,.68,1.12,.68,wood)
   this.cyl(a*1.6,.19,0,1.19,.16,1.19,brass)
  }
  this.cyl(0,1.07,0,7.56,.36,5.1,wood)
  this.cyl(0,1.24,0,7.58,.1,5.15,brass)
  this.cyl(0,1.3,0,7.46,.1,5.06,felt)
  this.shape('ring',0,1.35,0,7.42,5.5,5,0x301f23)
  this.shape('ring',0,1.356,0,6.41,.4,4.16,brass)
  for(let j=0;j<7;j++){
   const a=j*TAU/8+TAU/8,x=Math.sin(a)*4.51,z=Math.cos(a)*3.29
   this.cyl(x,.47,z,.17,1,.17,brass)
   this.box(x,.95,z,1.63,.32,1.34,0x422a27,a)
   this.box(x+Math.sin(a)*.56,1.58,z+Math.cos(a)*.56,1.68,1.54,.22,0x452a24,a)
   this.box(x+Math.sin(a)*.56,2.35,z+Math.cos(a)*.56,1.68,.04,.22,brass,a)
  }
  if(k==='hall'){
   this.cyl(0,1.48,0,1.13,.25,1.13,night)
   this.cyl(0,1.68,0,.74,.2,.74,brass)
   this.cyl(0,2,0,.22,.85,.22,brass)
   for(let i=0;i<10;i++)this.cyl(0,2.26+i*.109,0,.51+i*.108,.12,.51+i*.108,i===9?glow:brass)
   this.cyl(0,3.319,0,1.32,.04,1.32,wood)
   for(const s of [-1,1])this.shape('ring',s*.69,2.9,0,.68,2,.81,brass,0,0,Math.PI/2)
   this.sign('P28',0,1.52,.57,.72,.24)
   this.chip(-1.66,.35,8,0xc3403b);this.chip(-2.08,-.14,5,night)
   this.deck(1.7,.3)
  }else if(casino)this.wheel()
  else if(k==='nard'){
   this.box(0,1.45,0,5.35,.18,3.48,wood)
   for(let j=0;j<12;j++)for(const s of [-1,1]){
    const x=(j-5.5)*.417
    for(let n=0;n<6;n++)this.box(x,1.56,s*(1.49-n*.21),.34-n*.05,.03,.21,(j+(s+1)/2)%2?brass:ivory)
    for(let n=0;n<[2,0,0,0,0,5,0,3,0,0,0,5][j];n++)this.cyl(x,1.63,s*(1.53-n*.32),.318,.16,.318,((j===0||j===11)===(s>0))?night:ivory)
   }
   this.box(0,1.59,0,.12,.15,3.5,brass)
  }else if(k==='city'){
   for(let n=-3;n<=3;n++)for(const s of [-1,1]){
    this.box(n*.68,1.43,s*1.4,.63,.14,.47,ivory)
    this.box(n*.68,1.51,s*1.4,.62,.06,.21,(n+3)%3?0xffab4a:0x489cde)
    this.box(n*.55,1.7,s*.63,.42,.3+Math.abs(n)*.42,.51,n%2?0x72aaaf:0xc39965)
   }
  }else{
   this.deck(-2.11,-.32)
   for(let j=-2;j<=2;j++){
    const c=k==='uno'?[0xf5c345,0x4482f1,0x49be8e,0xe27560,0x4482f1][j+2]:0x24496e
    this.box(j*.82,1.385,.37,.77,.038,1.12,ivory)
    this.box(j*.82,1.413,.37,.68,.028,1.03,c)
    this.box(j*.82,1.44,.37,.3,.026,.29,brass,.79)
   }
   if(k==='poker'||k==='21')for(let j=0;j<4;j++)this.chip(1.92-.55*j,-.78,4+j*2,[0xbd4147,0x338e81,night,brass][j])
  }
 }
 deck(x,z){
  for(let i=0;i<14;i++)this.box(x,1.38+i*.022,z,.86,.021,1.24,i%4?ivory:0x234161,.17)
  this.box(x,1.69,z,.78,.024,1.11,night,.17)
  this.box(x,1.71,z,.28,.018,.28,brass,.95)
 }
 wheel(){
  this.cyl(0,1.47,0,4.2,.22,4.2,wood)
  this.cyl(0,1.61,0,3.96,.14,3.96,brass)
  this.cyl(0,1.72,0,3.8,.11,3.8,night)
  for(let j=0;j<37;j++){
   const a=j*TAU/37,s=Math.sin(a),c=Math.cos(a)
   this.box(1.47*s,1.79,1.47*c,.233,.08,.56,!j?0x299452:red.has(order[j])?0xcc3137:0x142136,a)
  }
  this.shape('ring',0,1.82,0,3.52,1,3.52,brass)
  this.cyl(0,1.84,0,2.28,.22,2.28,wood)
  this.shape('fir',0,2.13,0,2.02,.58,2.02,brass)
  this.cyl(0,2.4,0,.21,.56,.21,ivory)
  this.box(0,2.54,0,1.16,.11,.12,brass)
  const ball=this.moving('ball',.19,.19,.19,0xffffff)
  ball.position.set(0,1.96,1.48)
  this.ticks.push(()=>{
   if(!this.spin)return
   const u=this.reduce?1:Math.min(1,(this.now-this.spin.time)/4.3)
   const theta=this.spin.start+this.spin.travel*(1-(1-u)**2.4),r=1.48+.38*Math.sin(Math.PI*u**.52)
   ball.position.set(r*Math.sin(theta),1.935+(u>.66?.15*Math.abs(Math.sin(u*53))*(1-u)*3:.06),r*Math.cos(theta))
   if(u===1){
    const j=this.spin.slot,v=order[j]
    this.lastSlot=j
    this.result=v+' · '+(!v?'зелёное':red.has(v)?'красное':'чёрное')
    this.spin=null;this.refresh()
   }
  })
 }
 display(msg,links,sub=''){
  const html=`<div>${esc(msg)}</div>${sub?'<small>'+esc(sub)+'</small>':''}<div class="p45row">${links}</div>`
  if(html!==this.lastHtml){
   const scroll=this.panel.querySelector('.p45row')?.scrollLeft||0
   this.panel.innerHTML=html;this.panel.querySelector('.p45row').scrollLeft=scroll;this.lastHtml=html
  }
 }
 office(){
  const data=this.model.read()
  if(!data)return this.host.leave()
  const board=this.key==='board',g=data.group
  this.caption.textContent=g.badge+' '+g.name
  this.rail.innerHTML=b('hq','Кабинет',!board)+b('board','Совет',board)+b('style','Облик')+b('exterior','На улицу')
  this.sign(g.name,0,4.72,-8.34,6.42,1.14,'#89ffde')
  const depth=board?5:2.1
  this.box(0,1.28,0,5.6,.24,depth,wood)
  this.box(0,1.415,0,5.51,.04,depth-.08,brass)
  this.box(0,1.46,0,5.42,.07,depth-.14,0x42312a)
  for(const s of [-1,1]){
   this.box(s*2.35,.61,0,.26,1.22,depth*.79,wood)
   for(let j=0;j<3;j++){
    const z=1.86*(j-1)
    if(!board&&j!==1)continue
    this.box(s*3.47,1.13,z,1.19,.25,1.33,night)
    this.box(s*4.05,1.77,z,.2,1.49,1.33,night)
    this.cyl(s*3.47,.53,z,.18,1,.18,brass)
    this.box(s*2.3,1.54,z,.56,.05,.82,ivory)
    this.cyl(s*1.94,1.62,z+.59,.21,.23,.21,ivory)
   }
  }
  if(board){
   this.box(0,2.85,-3.85,5.7,2.77,.16,night)
   this.sign('Совет партнёров',0,3.54,-3.74,5.19,.83)
   this.sign('Решений: '+data.decisions.length,0,2.49,-3.74,4.3,.74,'#75ffc7')
  }else{
   this.box(0,2.54,-.54,3.44,1.86,.13,night)
   this.box(0,1.72,-.54,.18,.46,.17,brass)
   this.sign('Резерв',0,2.84,-.45,3.18,.56)
   this.sign(fmt(g.balance)+' ₽',0,2.14,-.45,3.18,.63,'#7effd4')
   this.box(0,1.535,.61,1.73,.076,.56,night)
  }
  this.rot=.16;this.tilt=board?.4:.26;this.jump(0,2.1,0,board?11:9,true)
  this.refresh=()=>{
   const state=this.model.read()
   if(!state)return this.host.leave()
   const {group,decisions}=state
   const net=group.companies.reduce((x,v)=>x+v.profit,0)
   if(board){
    this.display('Совет · '+group.members.map(m=>m.name).join(', '),
     decisions.map(d=>b('vote'+d.id,d.title+' · '+d.voters.filter(v=>v.yes).length+'/'+d.voters.length,!d.agreed)).join('')+b('manage','Все решения'),
     decisions.length?'Выберите вопрос для просмотра и голосования':'Новых вопросов нет')
   }else this.display('Итог недели '+fmt(net)+' ₽ · резерв '+fmt(group.balance)+' ₽',
    b('manage','Управление',true)+group.companies.map(f=>b('co'+f.id,f.name+' · '+fmt(f.mine)+'%')).join(''),
    'Ваша доля указана для каждой компании')
  }
  this.refresh()
 }
 market(){
  this.caption.textContent='Биржевой зал'
  this.rail.innerHTML=b('market','Рынок',true)+b('crypto','Крипта')+b('folio','Портфель')+b('orders','Заявки')+b('ops','Операции')
  this.box(0,1.28,0,7.6,.23,3.6,wood)
  for(const x of [-3.5,3.5])this.box(x,.61,0,.14,1.23,3.32,brass)
  const screens=[]
  for(const j of [-1,0,1]){
   const x=j*2.15
   this.box(x,1.88,-.38,.13,1.1,.12,night)
   this.box(x,2.68,-.33,2.14,1.68,.2,night)
   screens.push(this.sign('',x,2.68,-.2,2.04,1.56))
   this.target('stock'+(j+1),x,2.68,-.25,2.14,1.68,.24)
  }
  this.sign('P28   /   CAPITAL',0,5.2,-8.4,5.5,.87)
  for(let n=0;n<4;n++)for(let k=0;k<14;k++)this.box((k-6.5)*.14,1.44,.64+.16*n,.12,.037,.13,night)
  this.cyl(1.46,1.67,.88,.51,.51,.51,ivory);this.cyl(1.46,1.94,.88,.43,.01,.43,wood)
  this.rot=.06;this.tilt=.2;this.jump(0,2.79,0,10.43,true)
  this.refresh=()=>{
   const state=this.model.read(),rows=state.rows
   if(this.snapshot===JSON.stringify(state))return
   this.snapshot=JSON.stringify(state);this.stocks=rows
   screens.forEach(([ctx,tex],n)=>{
    const row=rows[n]
    ctx.canvas.height=384;ctx.fillStyle='#061425';ctx.fillRect(0,0,512,384)
    if(!row){
     ctx.fillStyle='#78a5ba';ctx.font='bold 54px sans-serif'
     ctx.fillText(['P28','НЕТ ЦЕН','РЫНОК'][n],32,207,460)
    }else{
     const x=row.change
     const move=x==null?'—':(x>0?'+':'')+x.toFixed(2)+'%'
     ;[row.key,row.price,move,row.status].forEach((value,i)=>{
      ctx.fillStyle=i===2?(x<0?'#ff8b89':'#7efad4'):i===3?'#a1bdd3':'#ecf5ff'
      ctx.font='bold '+[82,64,61,44][i]+'px sans-serif';ctx.fillText(value,28,90+i*83,462)
     })
    }
    tex.needsUpdate=true
   })
   this.dirty=true
   this.display('Счёт '+state.value+' · позиций '+state.count,rows.map((r,j)=>b('stock'+j,r.key+' · '+r.price,r.owned)).join('')||b('market','Каталог',true),rows.length?'Коснитесь тикера для графика и заявки':'Котировки пока недоступны')
  }
  this.refresh()
 }


 stadium(){
  this.min=10;this.max=96;this.rot=.05;this.tilt=.64
  this.jump(0,0,0,48,true)
  this.box(0,-.4,0,52,.74,44,0x195950)
  for(let j=0;j<14;j++)this.box((j-6.5)*1.5,0,0,1.5,.1,13.6,j%2?0x238957:0x31995d)
  const line=(x,z,w,d)=>this.box(x,.064,z,w,.025,d,ivory)
  line(0,0,.065,13.6)
  this.shape('ring',0,.085,0,3.66,.35,3.66,ivory)
  for(const s of [-1,1]){
   line(0,6.8*s,21,.064);line(s*10.47,0,.065,13.6)
   for(const [w,d] of [[3.3,8.06],[1.1,3.66]]){
    line(s*(10.5-w),0,.06,d)
    for(const t of [-1,1])line(s*(10.5-w/2),t*d/2,w,.06)
   }
   for(const v of [-1,1])this.box(10.5*s,.42,.76*v,.08,.8,.08,ivory)
   this.box(s*10.5,.8,0,.08,.08,1.56,ivory)
  }
  for(let n=0;n<64;n++){
   const a=n/64*TAU,x=Math.sin(a),z=Math.cos(a)
   for(let j=0;j<9;j++){
    const r=14.7+j*.54
    this.box(x*r,.23+j*.5,z*r,2.24,.57,.72,j===4?glow:0x37536c,a)
    for(let i=0;i<5;i++){
     const p=a+i*.018
     this.box(Math.sin(p)*r,.68+j*.5,Math.cos(p)*r,.21,.38,.2,[0x1b395c,0x799ddc,ivory,0xdb584a][(n*i+2*j)%4],p)
    }
   }
   this.box(x*18,5.87,z*18,1.89,.36,2.4,0xb7bdca,a)
   this.box(x*16.88,5.74,z*16.88,1.72,.24,.14,'!#f2fcff',a)
   if(n%4===0)this.box(x*18.62,3,z*18.62,.24,6,.22,white45,a)
  }
  const d=this.model.read()
  if(!d)return this.host.leave()
  let count=0
  for(const [side,team] of (d.teams||[]).entries()){
   const formation=new Map()
   for(const p of d.players||[]){
    if(p.teamId!==team.id||!p.startXI||!p.grid)continue
    const [r,k]=String(p.grid).split(':').map(Number)
    if(!r||!k)continue
    if(!formation.has(r))formation.set(r,[])
    formation.get(r).push(k)
   }
   const lines=[...formation.keys()].sort((a,b)=>a-b)
   lines.forEach((v,i)=>{
    const row=formation.get(v)
    for(let j=0;j<row.length;j++){
     const x=(side?1:-1)*(9.5-i*8.15/Math.max(1,lines.length-1)),z=13.6*((j+1)/(row.length+1)-.5)
     this.cyl(x,.4,z,.45,.65,.45,side?0xf9bf54:0x4777ed)
     this.shape('ball',x,.89,z,.35,.35,.35,ivory);count++
    }
   })
  }
  const card=this.moving('box',.92,1.3,.07,0xffcf45)
  card.visible=false
  this.rail.innerHTML=b('wide','Панорама',true)+b('vip','Ложа')+b('tactics','Сверху')+b('teams','Составы')+b('stats','Статистика')
  const board=this.sign('',0,5,-12.6,9,2.1)
  this.refresh=()=>{
   const cur=this.model.read()
   if(!cur)return this.host.leave()
   const x=cur.match,latest=cur.events?.at(-1)
   const result=x.score?.[0]!=null?x.score.join(' : '):'—'
   const headline=x.h+'  '+result+'  '+x.a
   const tag=x.s==='Live'?Math.floor((x.sec||0)/60)+'′':x.s==='Finished'?'Завершён':'До матча'
   this.caption.textContent=headline
   const event=latest?this.model.event(latest):'Нет событий'
   if(this.snapshot!==headline+tag+event){
    const [ctx,tex]=board
    ctx.fillStyle='#061425';ctx.fillRect(0,0,512,128)
    ctx.fillStyle='#a5ffde';ctx.fillText(result+'   '+tag,256,64,480)
    tex.needsUpdate=true
    this.snapshot=headline+tag+event;this.dirty=true
    card.visible=!!latest&&/card/i.test(latest.name)
    if(card.visible){
     card.material.color.set(/red|second/i.test(latest.name)?0xff4648:0xffe055)
     card.position.set(0,2.2,0)
    }
   }
   this.display(tag+' · '+event,b('events','События',true)+b('odds','Исходы')+(this.model.picks()?b('slip','Купон · '+this.model.picks()):''),count?'Стартовая схема · без трекинга игроков':'Стартовый состав пока недоступен')
  }
  this.refresh()
 }
 act(id){
  const leave=(...args)=>this.host.leave(()=>this.model.go(...args))
  if(this.mode==='office'){
   if(id==='hq'||id==='board'){this.model.selection=id;return this.host.rebuild()}
   if(id.startsWith('vote'))return leave('decision',+id.slice(4))
   if(id.startsWith('co'))return leave('company',+id.slice(2))
   return leave(id)
  }
  if(this.mode==='market'){
   if(id.startsWith('stock')){
    const r=this.stocks[+id.slice(5)];if(r)leave('ticker',r.key)
   }else leave(id)
  }else if(this.mode==='stadium'){
   if(!['wide','vip','tactics'].includes(id))return leave(id)
   this.rot=id==='vip'?.36:.05
   this.tilt=id==='vip'?.31:id==='wide'?.64:1.42
   this.jump(0,0,0,id==='vip'?15:id==='wide'?48:39)
   this.rail.querySelectorAll('button').forEach(el=>el.setAttribute('aria-pressed',el.dataset.do===id))
  }else if(id==='spin'){
   if(this.spin)return
   const slot=Math.floor(Math.random()*37),start=(this.lastSlot||0)*TAU/37
   this.spin={time:this.now,start,slot,travel:4*TAU+slot*TAU/37-start}
   this.result='Вращение';this.dirty=true;this.refresh()
  }else if(id==='play')leave(this.key)
  else if(['tour','city45'].includes(id))leave(id)
  else if(Object.hasOwn(rooms,id)){this.model.selection=id;this.host.rebuild()}
 }
}
const white45=0xdde8fa
