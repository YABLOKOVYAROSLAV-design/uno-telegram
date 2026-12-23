// Presentation only. All transitions leave via the original HTML page.
import {Room} from './rooms45.js'
import {button as b,fmt,clamp,TAU} from './orbit45.js'

const graphite=0x18272c,slate=0x384950,gold=0xd6ac60,glass=0x20665f
const mint='!#70f6c2',warm='!#ffda88',rose='!#ff8795'
const money=n=>fmt(n)+' ₽'
const share=n=>n.toLocaleString('ru-RU',{maximumFractionDigits:4})+'%'

export class World extends Room{
 build(){
  this.mode=this.model.kind||this.model.mode
  this.key=this.model.selection||'hq'
  this.host.querySelector('.p45tools').replaceChildren()
  this.rail.replaceChildren();this.panel.replaceChildren()
  this.min=3;this.max=30
  this.host.querySelector('.p45top small').textContent='P28   /   '+({office:'HOLDING',company:'CITY',market:'CAPITAL',candles:'CAPITAL',predictions:'EVENTS',stadium:'ARENA'})[this.mode]
  if(!this.model.read())return this.host.leave()
  if(this.mode==='stadium')this.stadium()
  else{
   this.lounge()
   if(this.mode==='office')this.office()
   else if(this.mode==='market')this.market()
   else if(this.mode==='company')this.company()
   else if(this.mode==='candles')this.candles()
   else this.predictions()
  }
  this.run()
  if(this.refresh)this.timer=setInterval(()=>{if(!document.hidden&&!this.dead)this.refresh()},1800)
 }
 // Size the installation for narrow phones without flattening the perspective.
 fit(width,min){return Math.max(min,width*1.32/this.cam.aspect)}
 // An open rotunda leaves the sightline to the desk clear at full phone zoom.
 lounge(){
  this.cyl(0,-.8,0,66,1.3,66,0x0c202a)
  this.cyl(0,-.19,0,20,.42,20,graphite)
  for(const [w,c] of [[11.7,slate],[12.2,gold],[17,slate],[19.85,mint]])
   this.shape('ring',0,.025,0,w,.65,w,c)
  for(let i=0;i<80;i++){
   const a=TAU*i/80
   this.box(7.4*Math.sin(a),.045,7.4*Math.cos(a),.052,.03,i%5?.21:.73,i%5?slate:gold,a)
  }
  for(const sign of [-1,1]){
   for(let j=0;j<13;j++){
    const x=sign*(3.74+j*.37),z=-8.66+j*.25
    this.box(x,3.8,z,.27,7.6,.37,j%4?slate:glass)
    this.box(x,3.8,z+.19,.036,7.55,.03,j%4?gold:mint)
   }
   for(let j=0;j<3;j++){
    const x=sign*(4.55+j*.53),z=-4.5+j*.8,h=3.24-j*.67
    this.cyl(x,.4,z,.48,.8,.48,graphite)
    this.cyl(x,.81,z,.48,.06,.48,gold)
    this.cyl(x,h*.5+.84,z,.06,h,.06,warm)
   }
  }
  for(let i=0;i<42;i++){
   const a=TAU*i/42,r=19+i%3*3,x=r*Math.sin(a),z=r*Math.cos(a)
   const h=3+((i*17)%11)
   this.box(x,h*.5-1,z,2.85,h,2.72,i%2?0x152735:0x264452,a)
   for(let j=0;j<h-1;j++){
    this.box(x,j-.38,z,2.88,.17,2.75,(j+i)%7?0x367184:gold,a)
   }
  }
 }
 podium(w=8,d=4){
  for(const [y,h,r,c] of [[.13,.21,1,slate],[.26,.05,.97,warm],[.72,.88,.81,graphite],
    [1.18,.06,.94,gold],[1.26,.1,1,graphite],[1.33,.04,.96,glass]])
   this.box(0,y,0,w*r,h,d*r,c)
  for(const s of [-1,1])for(let i=-6;i<=6;i++)
   this.box(w*i*.058,.74,s*d*.41,.055,.83,.08,i%4?slate:gold)
 }
 // Architectural model. Its floors rise to the recorded level once, then the
 // shared orbit loop goes idle. No animation changes the simulation.
 tower(x,z,width,level,accent,index){
  const floors=clamp(level,1,8),unit=width*.46,base=1.36
  const layers=[]
  const block=(k,w,h,d,c,dx,y,dz)=>{
   const mesh=this.moving(k,w,h,d,c)
   mesh.position.set(x+dx,base+y,z+dz)
   layers.push({mesh,y,h})
  }
  for(let j=0;j<floors;j++){
   const y=unit*j,s=width*(1-.09*Math.floor(j/2))
   block('box',s,unit,s,'#183b40',0,y+unit*.5,0)
   block('box',s*1.04,unit*.1,s*1.04,'#648282',0,y+unit*.92,0)
   block('box',s*1.01,unit*.19,s*1.01,accent,0,y+unit*.52,0)
  }
  for(let j=-2;j<=2;j++){
   block('box',width*.037,unit*.83,width*.045,'#d7c693',j*width*.222,unit*.42,width*.51)
   block('box',width*.19,unit*.13,width*.24,j%2?'#36b090':'#efd492',j*width*.19,unit*.79,width*.59)
  }
  block('box',width*.38,unit*.44,width*.45,'#9b815b',0,unit*(floors+.22),0)
  if(this.reduce)return
  const rise=t=>{
   const f=1-(1-clamp((t-.05*index)/.86,0,1))**3
   for(const {mesh,y,h} of layers){
    mesh.position.y=base+y*f;mesh.scale.y=h*f
   }
   if(f===1)this.ticks.splice(this.ticks.indexOf(rise),1)
  }
  this.ticks.push(rise)
 }
 company(){
  const f=this.model.read()
  this.caption.textContent=f.name
  this.rail.innerHTML=b('overview','Предприятие',true)+b('cash','По дням')+b('district','Район')+b('report','Отчёт')+(f.manage?b('manage','Управление'):'')
  this.podium(7,5)
  this.sign(f.name,0,4.9,-4,6,1,'#ffda88','#16272b')
  this.sign(f.zone,0,.7,2.13,3.8,.72,'#78efca','#16272b')
  this.tower(0,-.7,1.89,f.level,'#66e7ba',0)
  for(const sign of [-1,1]){
   this.box(1.38*sign,1.37,-.29,.49,.036,2.97,slate)
   for(let i=0;i<5;i++)this.box(1.38*sign,1.4,-1.34+.5*i,.03,.015,.24,warm)
   this.cyl(2.99*sign,1.72,-1.76,.11,.73,.11,gold)
   this.shape('fir',2.99*sign,2.18,-1.76,.64,1.08,.64,0x2d8860)
  }
  f.branches.forEach((zone,i)=>{
   const x=[-2.27,2.27,2.27][i],z=i===2?-.96:.47
   this.tower(x,z,.85,1,'#ffdc90',i+1)
   this.target('district',x,1.8,z,.9,1,.9)
  })
  this.target('report',0,1.36+f.level*.33,-.7,1.55,f.level*.68,1.55)
  const max=Math.max(1,...f.chart.map(row=>Math.abs(row[1])))
  const step=5.8/Math.max(1,f.chart.length)
  this.box(0,1.81,1.71,6,.024,.4,slate)
  f.chart.forEach(([,value],i)=>{
   const x=step*(i+.5)-2.9,h=.42*value/max
   if(value)this.box(x,1.81+h/2,1.71,step*.69,Math.abs(h),.21,value>0?mint:rose)
   this.target('day'+i,x,1.81,1.71,step,.9,.42)
  })
  this.marker=this.moving('box',step*.94,.055,.49,0xffda88)
  this.showCompany('overview')
 }
 showCompany(key){
  const f=this.model.read()
  if(!f)return this.host.leave()
  const cash=key!=='overview',n=f.chart.length
  if(key.startsWith('day'))this.day=clamp(+key.slice(3),0,n-1)
  else if(key==='earlier'||key==='later')this.day=clamp(this.day+(key==='earlier'?-1:1),0,n-1)
  else this.day=n-1
  this.rot=cash?0:.28;this.tilt=cash?.19:.38
  this.jump(0,cash?1.86:2.47,cash?1.71:0,this.fit(cash?6.4:8,cash?6:10),!this.ready)
  this.ready=true
  this.pressed(cash?'cash':'overview')
  const row=f.chart[this.day]
  this.marker.visible=!!row&&cash
  if(cash&&row)this.marker.position.set(5.8*((this.day+.5)/n-.5),1.81,1.71)
  if(cash){
   this.display(row?row[0]+' · '+money(row[1]):'Нет данных по дням',
    (this.day>0?b('earlier','‹ Раньше'):'')+(this.day<n-1?b('later','Позже ›'):'')+b('report','Отчёт'),
    'Дневной результат · выше линии — доход, ниже — убыток')
  }else this.display(f.zone+' · уровень '+f.level+' · ваша доля '+share(f.mine),
   b('report','Отчёт',true)+(f.manage?b('manage','Управление'):''),
   'Итог недели '+money(f.net)+(f.branches.length?' · филиалы — '+f.branches.join(', '):''))
 }
 office(){
  super.office()
  const {group}=this.model.read()
  if(this.key==='board'){
   this.target('manage',0,2.85,-3.85,5.7,2.77,.16)
   this.jump(0,2.1,0,this.fit(8.7,11),true)
   return
  }
  this.rail.insertAdjacentHTML('afterbegin',b('firms','Компании'))
  this.tilt=.34;this.jump(0,2.42,0,this.fit(6.7,9),true)
  // Place the models on their own low plinth in front of the desk.
  this.box(0,1.18,2.78,6.6,.33,1.53,graphite)
  for(const s of [-1,1])this.box(2.8*s,.52,2.78,.22,1.03,1.3,slate)
  this.box(0,1.35,2.78,6.6,.025,1.53,gold)
  const rows=group.companies,step=6.1/rows.length,width=Math.min(.91,step*.65)
  const max=Math.max(1,...rows.map(f=>Math.abs(f.profit)))
  rows.forEach((f,i)=>{
   const x=step*(i+.5)-3.05,h=1.2*Math.abs(f.profit)/max
   this.box(x,1.45+h/2,2.78,width,.15+h,width,glass)
   this.box(x,1.54+h,2.78,width,.05,width,!f.profit?slate:f.profit>0?mint:rose)
   this.target('firm'+i,x,1.5+h/2,2.78,width,.4+h,width)
  })
  this.marker=this.moving('box',width,.045,.15,0xffda88)
  this.marker.visible=false
  this.firms=rows
  const officeRefresh=this.refresh
  this.refresh=()=>{
   if(!this.model.read())return this.host.leave()
   if(!this.inspecting)officeRefresh()
  }
 }
 inspectFirm(i){
  this.inspecting=true
  const f=this.firms[i]
  if(!f)return
  this.marker.visible=true
  this.marker.position.set(6.1*((i+.5)/this.firms.length-.5),1.4,3.41)
  this.rot=.06;this.tilt=.34;this.jump(0,1.84,2.78,this.fit(7,6))
  this.pressed('firms')
  this.display(f.name+' · неделя '+money(f.profit)+' · доля '+share(f.mine),
   b('co'+f.id,'К компании',true)+this.firms.map((c,j)=>b('firm'+j,c.name,j===i)).join(''),
   'Высота — размер результата. Зелёный — прибыль, розовый — убыток.')
 }
 market(){
  super.market()
  this.jump(0,2.73,0,this.fit(6.7,10),true)
  for(const x of [-3.24,-1.08,1.08,3.24])this.box(x,2.68,-.18,.025,1.72,.035,gold)
  for(const y of [1.825,3.55])this.box(0,y,-.18,6.49,.024,.035,mint)
  this.target('folio',0,1.48,.9,2.15,.22,.79)
  this.rail.insertAdjacentHTML('afterbegin',b('desk','Крупно'))
  this.desk=-1
 }
 candles(){
  const {bars,title,time}=this.model.read()
  this.caption.textContent=title
  this.rail.innerHTML=b('series','Период',true)+b('closeup','Крупно')+b('return','К графику')
  this.podium()
  const low=Math.min(...bars.map(v=>v[3])),high=Math.max(...bars.map(v=>v[2]))
  const y=v=>high===low?2.95:1.55+2.8*(v-low)/(high-low)
  const step=6.75/bars.length
  for(let i=0;i<5;i++)this.box(0,1.55+i*.7,-.72,7.3,.018,.02,slate)
  this.sign(time(bars[0][0])+' — '+time(bars.at(-1)[0]),0,4.99,-.72,6.7,.64,'#ffd991','#13212b')
  bars.forEach(([,o,h,l,c],i)=>{
   const x=step*(i+.5)-3.375,color=c>=o?mint:rose
   this.box(x,(y(h)+y(l))/2,0,step*.1,Math.max(.02,y(h)-y(l)),.06,color)
   this.box(x,(y(o)+y(c))/2,0,step*.62,Math.max(.03,Math.abs(y(c)-y(o))),.31,color)
   this.target('bar'+i,x,2.95,0,step,3,.35)
  })
  this.marker=this.moving('box',step*.94,.08,.54,0xffda88)
  this.chooseBar(bars.length-1)
  this.viewSeries(false,true)
 }
 chooseBar(index){
  const {bars,time,price}=this.model.read()
  this.index=clamp(index,0,bars.length-1)
  const [stamp,o,h,l,c]=bars[this.index]
  const x=6.75*((this.index+.5)/bars.length-.5)
  this.marker.position.set(x,1.41,0);this.dirty=true
  if(this.closeup)this.jump(x,2.95,0,6)
  this.display(time(stamp)+' · закрытие '+price(c),
   b('prev','‹ Раньше')+b('next','Позже ›')+b('return','К графику'),
   'Открытие '+price(o)+' · макс. '+price(h)+' · мин. '+price(l))
 }
 viewSeries(close,snap=false){
  this.closeup=close;this.pressed(close?'closeup':'series')
  this.rot=close?.08:.2;this.tilt=.21
  this.jump(close?this.marker.position.x:0,2.95,0,close?6:this.fit(7.7,9),snap)
 }
 predictions(){
  this.caption.textContent='Зал событий'
  this.rail.innerHTML=b('top','Polymarket',true)+b('local','Группа')+b('mine','Мои прогнозы')
  this.podium(7.5,4)
  for(const s of [-1,1]){
   this.box(s*3.49,3.54,-1,.18,4.42,.25,gold)
   this.box(s*3.49,3.54,-.84,.045,4.38,.05,mint)
   this.target(s<0?'prev':'next',s*3.49,3.54,-1,.4,4.42,.5)
  }
  this.box(0,3.76,-1.16,6.85,3.9,.26,graphite)
  this.board=this.sign('',0,3.76,-1,6.6,3.64)
  this.board[0].canvas.height=284
  this.target('open',0,3.76,-1,6.55,3.6,.32)
  this.columns=Array.from({length:4},(_,i)=>this.moving('cyl',.68,1,.68,[0x57edbd,0xffcf85,0x86b9ff,0xfb9ca0][i]))
  this.rot=.1;this.tilt=.23;this.jump(0,3.28,0,this.fit(7.9,10),true)
  this.source=this.model.selection||'top'
  this.index=0
  this.refresh=()=>{
   const rows=this.model.read()[this.source]
   const ix=rows.findIndex(r=>r.id===this.model.eventId)
   this.index=ix<0?clamp(this.index,0,Math.max(0,rows.length-1)):ix
   const row=rows[this.index]
   this.model.eventId=row?.id
   this.rows=rows
   const signature=JSON.stringify([this.source,this.index,rows.length,row])
   if(signature===this.snapshot)return
   this.snapshot=signature;this.dirty=true
   this.pressed(this.source)
   const [ctx,tex]=this.board
   ctx.fillStyle='#0c1a21';ctx.fillRect(0,0,512,284)
   const text=(s,y,size,color='#e7f2ef')=>{
    ctx.font='bold '+size+'px system-ui';ctx.fillStyle=color;ctx.fillText(s,22,y,470)
   }
   text(this.source==='top'?'POLYMARKET   /   ВЕРОЯТНОСТЬ':'ГРУППА   /   БАНК',36,18,'#75eabe')
   text(row?.question.slice(0,42)||'Событий пока нет',81,26)
   const colors=['#57edbd','#ffcf85','#86b9ff','#fb9ca0']
   this.columns.forEach((column,i)=>{
    const part=row?.parts[i]
    column.visible=!!part?.fraction
    if(!part)return
    const h=part.fraction*1.14
    column.position.set((i-(Math.min(4,row.parts.length)-1)/2)*1.3,1.35+h/2,.95)
    column.scale.y=h
    text(part.label+'   '+part.value,123+i*45,24,colors[i])
   })
   const history=row?.history
   if(history?.length>1&&row.parts.length===2){
    const from=history[0][0],span=history.at(-1)[0]-from
    const values=history.map(v=>v[1]),min=Math.min(...values),max=Math.max(...values)
    text(row.parts[0].label+' · '+share(100*min)+' — '+share(100*max),203,19,'#9cc8c1')
    ctx.beginPath()
    history.forEach(([t,value],i)=>{
     const x=22+465*(span?(t-from)/span:i/(history.length-1))
     const y=max===min?241:263-44*(value-min)/(max-min)
     ctx.lineTo(x,y)
    })
    ctx.strokeStyle=colors[0];ctx.lineWidth=4;ctx.stroke()
   }
   tex.needsUpdate=true
   this.display(row?(this.index+1)+' / '+rows.length+' · '+row.question:'Событий пока нет',
    (rows.length>1?b('prev','‹ Назад')+b('next','Далее ›'):'')+(row?b('open','К событию',true):''),
    row?[row.status,...row.parts.map(p=>p.label+' '+p.value)].join(' · '):'Выберите другую вкладку')
  }
  this.refresh()
 }
 stadium(){
  super.stadium()
  this.jump(0,0,0,this.fit(23,48),true)
  const data=this.model.read()
  // Trussed corner floodlights, netting and pitch-side LED strips.
  for(const s of [-1,1]){
   this.box(0,.43,s*8.15,21,.6,.12,graphite)
   this.box(0,.71,s*8.15,21,.04,.14,mint)
   for(let i=-5;i<=5;i++)this.beam([s*10.51,.79,.147*i],[s*10.93,.11,.147*i],.013,0xb7e6db)
   for(const v of [-1,1]){
    const x=s*11.7,z=v*10.3
    for(const a of [-1,1])this.beam([x+a*.6,0,z],[x+a*.3,8.7,z],.13,slate)
    for(let i=0;i<8;i++)this.beam([x-.38,i,z],[x+.38,i+1,z],.078,gold)
    this.box(x,8.8,z,2.9,1.56,.26,graphite)
    for(let i=-3;i<=3;i++)for(let j=-1;j<=1;j++)this.box(x+i*.38,8.8+j*.42,z, .29,.31,.31,'!#f3fcff')
   }
  }
  this.rail.insertAdjacentHTML('afterbegin',b('score','Табло')+b('rank','Таблица'))
  this.sign(data.match.h,-6.8,.42,-8.07,5.6,.55,'#8dc6ff','#15232e')
  this.sign(data.match.a,6.8,.42,-8.07,5.6,.55,'#ffda88','#15232e')
  this.sign(data.round||'P28   /   ARENA',0,6.61,-12.6,8,.95,'#ffd991','#16252d')
  this.target('score',0,5,-12.6,9,2.1,.2)
 }
 display(message,links,sub){
  // The stadium always refreshes its GL scoreboard. Replace only the text
  // below it to avoid recreating focused controls at every refresh.
  if(!this.scoreView)return super.display(message,links,sub)
  const d=this.model.read(),st=d.stats||{}
  const line=[['ballPossession','Владение, %'],['totalShots','Удары'],['shotsOnGoal','В створ'],['cornerKicks','Угловые']]
   .filter(([k])=>st[k+'Home']!=null&&st[k+'Away']!=null)
   .map(([k,n])=>n+' '+st[k+'Home']+' / '+st[k+'Away'])
  super.display(message,b('rank','Турнирная таблица')+b('stats','Статистика')+b('events','Хронология'),
   [d.round,d.venue,...line].filter(Boolean).join(' · '))
 }
 pressed(key){
  for(const el of this.rail.querySelectorAll('button'))el.setAttribute('aria-pressed',el.dataset.do===key)
 }
 act(id){
  const leave=(...args)=>this.host.leave(()=>this.model.go(...args))
  if(this.mode==='company'){
   if(['report','manage','district'].includes(id))return leave(id)
   return this.showCompany(id)
  }
  if(this.mode==='office'&&id.startsWith('firm'))return this.inspectFirm(+id.slice(4)||0)
  if(this.mode==='market'&&id==='desk'){
   this.desk=(this.desk+1)%(Math.min(3,this.stocks.length)+1)
   const row=this.desk<3?this.stocks[this.desk]:null
   this.rot=0;this.tilt=.16
   this.jump(row?(this.desk-1)*2.15:0,2.68,-.3,row?this.fit(2.4,3.5):this.fit(6.7,10))
   this.rail.querySelector('[data-do=desk]').textContent=row?'Следующий экран':'Крупно'
   return
  }
  if(this.mode==='candles'){
   if(id==='return')return leave()
   if(id==='series'||id==='closeup')return this.viewSeries(id==='closeup')
   return this.chooseBar(id.startsWith('bar')?+id.slice(3):this.index+(id==='prev'?-1:1))
  }
  if(this.mode==='predictions'){
   if(id==='mine')return leave('mine')
   if(id==='open')return this.rows.length&&leave(this.source,this.rows[this.index].id)
   if(['top','local'].includes(id)){this.model.selection=this.source=id;this.index=0}
   else if(this.rows.length)this.index=(this.index+(id==='prev'?-1:1)+this.rows.length)%this.rows.length
   this.model.eventId=null
   this.refresh();return
  }
  if(this.mode==='stadium'){
   if(id==='score'){
    this.scoreView=true;this.rot=.02;this.tilt=.15
    this.jump(0,5,-12.6,this.fit(10,12));this.pressed(id);this.refresh();return
   }
   this.scoreView=false;this.refresh()
   if(id==='wide'||id==='tactics'){
    this.rot=.05;this.tilt=id==='wide'?.64:1.42
    this.jump(0,0,0,this.fit(23,id==='wide'?48:39));this.pressed(id);return
   }
  }
  super.act(id)
 }
}
