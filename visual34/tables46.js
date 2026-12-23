// Orthographic tabletop. Coordinates are CSS pixels on the existing hit areas.
// Faces come from the public board and the local player's hand. No client-side dealing.
import * as T from './three160.js'
import {city,mafia,dice} from './board-tables.js'

const tau=Math.PI*2
const tint={r:'#d83651',y:'#ffb72a',g:'#009976',b:'#1763d4',w:'#2b2349'}
const pack={ink:'#15385d',berry:'#87254d',azure:'#0068a9'}
const clamp=(x,min,max)=>Math.min(max,Math.max(min,x))
function surface(width,height,paint){
 const c=document.createElement('canvas')
 c.width=width;c.height=height
 const g=c.getContext('2d')
 g.textAlign='center';g.textBaseline='middle'
 paint(g,width,height)
 const map=new T.CanvasTexture(c)
 map.colorSpace=T.SRGBColorSpace
 return map
}
function gradient(g,w,h,colors){
 const grad=g.createLinearGradient(0,0,w,h)
 colors.forEach((v,i)=>grad.addColorStop(i/(colors.length-1),v))
 return grad
}
function ring(g,r,c,width=2){
 g.beginPath();g.arc(0,0,r,0,tau);g.lineWidth=width;g.strokeStyle=c;g.stroke()
}
function pip(g,k,x,y,size,c){
 g.save();g.translate(x,y);g.scale(size/100,size/100)
 g.fillStyle=c
 const d={
  '♠':'M0 -51 C-11 -33 -48 -18 -46 7 C-45 32 -17 38 -6 21 L-4 18 Q-6 39 -19 48 L19 48 Q6 39 4 18 L6 21 C17 38 45 32 46 7 C48 -18 11 -33 0 -51Z',
  '♥':'M0 48 C-4 39 -49 9 -49 -18 C-49 -46 -15 -56 0 -29 C15 -56 49 -46 49 -18 C49 9 4 39 0 48Z',
  '♦':'M0 -51 L40 0 L0 51 L-40 0Z',
  '♣':'M-9 -5 A23 23 0 1 1 9 -5 A23 23 0 1 1 6 24 Q9 40 19 48 L-19 48 Q-9 40 -6 24 A23 23 0 1 1 -9 -5Z'
 }
 if(d[k])g.fill(new Path2D(d[k]))
 g.restore()
}
function face(g,code,back){
 const ivory='#fffcf2'
 g.fillStyle=gradient(g,200,288,['#fffefb','#fffaf0','#ebdec8'])
 g.fillRect(0,0,200,288)
 if(!code){
  g.fillStyle=gradient(g,200,288,[back,'#111a35',back]);g.fillRect(7,7,186,274)
  g.strokeStyle='#e7c98e';g.lineWidth=2;g.strokeRect(16,16,168,256)
  g.save();g.beginPath();g.rect(20,20,160,248);g.clip()
  for(let i=-16;i<17;i++){
   g.strokeStyle='#92f0e239';g.beginPath()
   g.moveTo(i*21,-20);g.lineTo(i*21+310,290);g.moveTo(i*21,290);g.lineTo(i*21+310,-20);g.stroke()
  }
  g.restore();g.translate(100,144)
  for(const a of [0,Math.PI]){
   g.save();g.rotate(a)
   g.fillStyle='#ffdc96';g.beginPath();g.moveTo(-16,-82);g.lineTo(0,-110);g.lineTo(16,-82);g.lineTo(0,-91);g.fill()
   g.restore()
  }
  g.fillStyle='#111f32';g.beginPath();g.arc(0,0,68,0,tau);g.fill()
  ring(g,67,'#ffdea2',4);ring(g,59,'#bd965d')
  g.font='italic 900 48px sans-serif';g.fillStyle='#ffe0a2';g.fillText('P28',-1,4,110)
  return
 }
 const wild=tint[code[0]],v=code[1]
 if(wild){
  g.fillStyle=gradient(g,200,288,[wild,wild,'#151931']);g.fillRect(6,6,188,276)
  g.fillStyle='#ffffff1a'
  for(let i=0;i<5;i++){
   g.beginPath();g.moveTo(6,189+i*20);g.lineTo(194,29+i*20);g.lineTo(194,42+i*20);g.lineTo(6,202+i*20);g.fill()
  }
  g.fillStyle=code[0]==='y'?'#422400':ivory
  const txt=({S:'⊘',R:'⇄',D:'+2',F:'+4',C:'◆'})[v]||v
  for(let i=0;i<2;i++){
   g.font='900 41px sans-serif';g.fillText(txt,39,39,51);g.translate(200,288);g.rotate(Math.PI)
  }
  g.translate(100,144)
  g.fillStyle='#10172a';g.beginPath();g.arc(0,0,79,0,tau);g.fill()
  if(code[0]==='w'){
   for(let i=0;i<4;i++){
    g.beginPath();g.arc(0,0,69,i*tau/4,i*tau/4+1.53)
    g.strokeStyle=tint['rbgy'[i]];g.lineWidth=19;g.stroke()
   }
   ring(g,56,'#ffecb3',3)
  }else ring(g,76,ivory,6)
  g.fillStyle=ivory;g.font='900 118px sans-serif'
  g.lineWidth=10;g.strokeStyle='#111528';g.strokeText(txt,0,9,133)
  g.fillText(txt,0,9,133)
  if('69'.includes(v))g.fillRect(-28,53,56,7)
 }else{
  const c='♥♦'.includes(v)?'#c12242':'#121f3a',value=code[0]==='T'?'10':code[0]
  for(let i=0;i<2;i++){
   g.fillStyle=c;g.font='bold 62px sans-serif';g.fillText(value,37,42,58)
   pip(g,v,36,95,36,c)
   g.translate(200,288);g.rotate(Math.PI)
  }
  // Framed suit medallion and rank ornament for court cards.
  g.translate(100,144)
  if('JQK'.includes(code[0])){
   g.strokeStyle='#b28345';g.lineWidth=4
   g.beginPath();g.moveTo(-54,-33);g.lineTo(-64,-84);g.lineTo(-25,-57)
   g.lineTo(0,-98);g.lineTo(25,-57);g.lineTo(64,-84);g.lineTo(54,-33)
   g.stroke()
   ring(g,56,'#b28345',4);ring(g,50,'#dfc99e',3)
   pip(g,v,0,0,78,c)
  }else{
   ring(g,60,'#d7bd85',3);pip(g,v,0,0,98,c)
  }
 }
}
// A single rounded stock geometry for each card. UVs are normalized to its full face.
function stock(){
 const s=new T.Shape()
 s.moveTo(-81,-144);s.lineTo(81,-144);s.quadraticCurveTo(100,-144,100,-125)
 s.lineTo(100,125);s.quadraticCurveTo(100,144,81,144)
 s.lineTo(-81,144);s.quadraticCurveTo(-100,144,-100,125)
 s.lineTo(-100,-125);s.quadraticCurveTo(-100,-144,-81,-144)
 const shape=new T.ExtrudeGeometry(s,{depth:.72,bevelEnabled:true,bevelThickness:.14,bevelSize:1.5,bevelSegments:1,curveSegments:5})
 const pos=shape.attributes.position,uv=shape.attributes.uv
 // ExtrudeGeometry emits the back cap first. Keep it independent of the
 // public face, so a card in flight always shows the pack on its reverse.
 const caps=shape.groups[0].count
 shape.clearGroups()
 shape.addGroup(0,caps/2,2)
 shape.addGroup(caps/2,caps/2,0)
 shape.addGroup(caps,pos.count-caps,1)
 for(let i=0;i<pos.count;i++){
  const x=i<caps/2?-pos.getX(i):pos.getX(i)
  uv.setXY(i,(x+100)/200,(pos.getY(i)+144)/288)
 }
 return shape
}
function chip(g,ink,kind,count){
 g.translate(100,100)
 g.fillStyle=ink;g.fillRect(-100,-100,200,200)
 if(kind==='chip'){
  for(let i=0;i<12;i++){
   g.rotate(tau/12);g.fillStyle='#fff3d4';g.fillRect(-12,71,24,30)
   g.fillStyle='#10152688';g.fillRect(-15,69,3,31)
  }
  ring(g,68,'#ffe9b9',4);ring(g,54,'#ffffff8e',2)
  g.fillStyle='#fff6d8';g.font='bold 67px serif';g.fillText('◆',0,4)
 }else{
  const white=ink==='#ffe4b2'
  g.fillStyle=gradient(g,150,155,white?['#fff8df','#ffc780']:['#425070','#0b1424'])
  g.fillRect(-100,-100,200,200)
  ring(g,90,'#fff2bcac',5);ring(g,69,white?'#a4662e':'#d6a461',5)
  ring(g,59,'#ffffe650',3);ring(g,50,'#12153225',3)
  if(count>5){
   g.font='900 88px sans-serif';g.fillStyle=white?'#382011':'#fffbdd';g.fillText(String(count),0,5,121)
  }
 }
}
function shadowMap(g){
 g.translate(64,64)
 const grad=g.createRadialGradient(0,0,12,0,0,64)
 grad.addColorStop(0,'#000000ad');grad.addColorStop(.58,'#00000070');grad.addColorStop(1,'#00000000')
 g.fillStyle=grad;g.fillRect(-64,-64,128,128)
}

export class LiveTable{
 constructor(fail){
  this.fail=fail
  this.gl=new T.WebGLRenderer({alpha:true,antialias:true,powerPreference:'low-power'})
  this.el=this.gl.domElement;this.el.setAttribute('aria-hidden','true')
  this.el.className='table46'
  this.events=new AbortController()
  this.el.addEventListener('webglcontextlost',e=>{e.preventDefault();this.fail()},{signal:this.events.signal})
  this.camera=new T.OrthographicCamera(-1,1,1,-1,.1,2200)
  this.camera.position.z=1100
  this.scene=new T.Scene()
  this.shelf=new Map()
  this.transient=[]
  this.reduced=matchMedia('(prefers-reduced-motion: reduce)')
  this.reduced.addEventListener('change',()=>this.resize(true),{signal:this.events.signal})
  this.motion=[]
  this.ob=new ResizeObserver(entries=>this.resize(entries.some(e=>e.target===this.fan&&this.fan.offsetHeight!==this.fanH)))
  this.scroll=()=>{
   if(this.scrolling)return
   this.scrolling=requestAnimationFrame(()=>{this.scrolling=0;this.resize(true)})
  }
  document.addEventListener('visibilitychange',()=>{
   if(document.hidden)cancelAnimationFrame(this.frame)
   else this.resize(true)
  },{signal:this.events.signal})
 }
 resource(key,fn){
  if(!this.shelf.has(key))this.shelf.set(key,fn())
  return this.shelf.get(key)
 }
 material(key,paint,w=200,h=288,lit=false){
  return this.resource('mat'+key,()=>{
   const map=surface(w,h,paint)
   return lit?new T.MeshPhongMaterial({map,shininess:27,specular:0x434044}):new T.MeshBasicMaterial({map})
  })
 }
 clearModel(){
  this.scene.clear()
  this.motion=[]
  for(const instance of this.transient)instance.dispose()
  this.transient.length=0
  // Do not keep a revealed private role in a cached nameplate after closing it.
  for(const [key,material] of this.shelf)if(key.startsWith('matname')){
   material.map.dispose();material.dispose()
   this.shelf.delete(key)
  }
 }
 basic(color){return this.resource('basic'+color,()=>new T.MeshPhongMaterial({color,shininess:42,specular:0x403642}))}
 add(parent,geo,mat,x=0,y=0,z=0){
  const m=new T.Mesh(geo,mat);parent.add(m);m.position.set(x,y,z);return m
 }
 shade(x,y,w,h){
  const mat=this.resource('shadow',()=>new T.MeshBasicMaterial({map:surface(128,128,shadowMap),transparent:true,depthWrite:false}))
  const ground=this.resource('plane',()=>new T.PlaneGeometry())
  const m=this.add(this.scene,ground,mat,x+1,y-4,-70)
  m.scale.set(w*1.52,h*1.57,1)
  return m
 }
 locate(node){
  const r=node.getBoundingClientRect()
  return {x:r.x+r.width/2-this.bounds.x-this.w/2,y:this.h/2+this.bounds.y-r.y-r.height/2,
          w:node.offsetWidth,h:node.offsetHeight}
 }
 // Preserve each interactive element's projected centre under the fixed camera.
 card(code,pos,angle=0,depth=0,layers=1,enter=-1,from=null){
  const {x,y,w,h}=pos
  const block=new T.Group();this.scene.add(block)
  const pile=Math.min(9,layers)
  const geo=this.resource('stock',stock)
  const ink=this.back
  const reverse=this.material('back'+ink,g=>face(g,null,ink),200,288,true)
  const top=code?this.material('face'+code,g=>face(g,code,ink),200,288,true):reverse
  const edge=this.basic('#f4ebd6')
  const shadow=this.shade(x,y-pile*.72,w,h)
  const tilt=this.slot.room==='uno'?.48:depth===30?.18:.41
  for(let i=0;i<pile;i++){
   const cover=i===pile-1?top:this.basic(i%2?'#9e7d54':'#f9dfb9')
   const m=this.add(block,geo,[cover,edge,reverse],0,0,(i-pile+1)*1.95)
   m.scale.set(w/200,h/288,1.96)
   m.rotation.z=angle+(i===pile-1?0:((i%3)-1)*.025)
  }
  block.position.set(x,y,depth);block.rotation.x=-tilt
  if(enter>=0){
   const sx=from?.x??-this.w*.36,sy=from?.y??this.h*.44
   this.motion.push(t=>{
    const u=clamp((t-enter)/385,0,1),a=Math.sin(u*Math.PI),d=1-u*u*(3-2*u)
    block.visible=t>=enter
    block.position.set(x+(sx-x)*d,y+(sy-y)*d+a*16,depth+105*a+30*d)
    block.rotation.set(-tilt-.34*a,from ? .23*a : -Math.PI*d,.29*d)
    block.scale.setScalar(.86+.14*u)
    shadow.visible=t>=enter
    shadow.position.set(block.position.x+1,block.position.y-4-pile*.72-10*a,-70)
    return u<1
   })
  }
  return block
 }
 disc(x,y,d,color,n=1,kind='chip',travel=null,count=0){
  const group=new T.Group();this.scene.add(group)
  const mat=this.material(kind+color+count,g=>chip(g,color,kind,count),200,200,true)
  const side=this.basic(color)
  const geo=this.resource('disc',()=>new T.CylinderGeometry(.5,.5,1,32).rotateX(Math.PI/2))
  const h=d*(kind==='chip'?.125:.235)
  for(let i=0;i<n;i++){
   const m=this.add(group,geo,[side,mat,side],0,0,i*(h+.4))
   m.scale.set(d,d,h);m.rotation.z=kind==='chip'?i*.18:Math.PI/2
  }
  const shadow=this.shade(x,y,d,d*.83)
  // Fine brass lip catches grazing light on the last piece of each stack.
  const rim=this.resource('lip',()=>new T.TorusGeometry(.466,.021,5,32))
  this.add(group,rim,this.basic(kind==='chip'?'#ffedc5':'#d7a262'),0,0,(n-1)*(h+.4)+h/2).scale.setScalar(d)
  group.position.set(x,y,9);group.rotation.x=kind==='chip'?-.84:-.53
  if(travel)this.motion.push(t=>{
   const u=clamp(t/310,0,1),a=Math.sin(Math.PI*u),r=1-u*u*(3-2*u)
   group.position.set(x+(travel.x-x)*r,y+(travel.y-y)*r+a*13,9+a*52)
   group.rotation.y=.48*a
   group.rotation.z=kind==='chip'?r*1.35:0
   shadow.position.set(group.position.x+1,group.position.y-4-10*a,-70)
   return u<1
  })
 }
 uno(){
  const {host,top,prev,remaining}=this.slot
  const deck=host.querySelector('#deck'),pile=host.querySelector('#pile')
  const a=this.locate(deck),b=this.locate(pile.lastElementChild)
  const deckStack=this.card(null,a,.082,12,Math.max(1,Math.ceil(remaining/9)))
  // A raised, enamelled seal repeats the active colour even on a wild.
  const color=tint[this.slot.color]||'#fff3bd'
  const medallion=this.resource('seal',()=>new T.CylinderGeometry(.5,.5,1,48).rotateX(Math.PI/2))
  const seal=this.add(deckStack,medallion,this.basic(color),0,0,2.1)
  seal.scale.set(a.w*.61,a.w*.61,1.8)
  const crest=this.material('crest',g=>{
   g.translate(80,80);g.fillStyle='#111f32';g.fillRect(-80,-80,160,160)
   ring(g,75,'#ffe0a2',7);g.fillStyle='#ffe0a2';g.font='italic 900 60px sans-serif'
   g.fillText('P28',-1,4,130)
  },160,160,true)
  const coin=this.add(deckStack,medallion,[this.basic('#ce9849'),crest,crest],0,0,3.8)
  coin.scale.set(a.w*.51,a.w*.51,1.8)
  coin.rotation.z=.082+Math.PI/2
  this.current.remaining=remaining
  if(this.previous?.remaining>remaining)this.motion.push(t=>{
   const u=clamp(t/280,0,1),bounce=Math.sin(Math.PI*u)
   deckStack.position.set(a.x+2*bounce,a.y-4*bounce,12+6*bounce)
   deckStack.rotation.z=.048*bounce
   return u<1
  })
  // Multiple discards are already flown one by one by the game's event renderer.
  // Stable angular offsets preserve the order and reveal just the edges underneath.
  const cards=[...(prev||[]),top].slice(-3)
  cards.forEach((v,i)=>{
   const offset=cards.length-i-1
   const tile=this.card(v,{...b,x:b.x-3*offset,y:b.y+offset},.13*offset-.07,10-5*offset)
   if(!offset&&this.previous&&this.previous.pile!==cards.join())this.motion.push(t=>{
    // Settle under the existing event flights without dealing a second copy.
    const u=clamp(t/425,0,1),a=Math.sin(u*Math.PI)
    tile.position.z=10+a*22
    tile.rotation.set(-.48+.18*a,.33*a,.14*a)
    return u<1
   })
  })
  this.current.pile=cards.join()
 }
 cards(){
  const {host,room,pot,remaining}=this.slot
  const entries=[...host.querySelectorAll('.pc')]
  let delay=0
  entries.forEach((node,i)=>{
   const code=node.dataset.face,pos=this.locate(node)
   const trump=node.closest('.trump'),pair=node.closest('.pair')
   let angle=0,layers=1,depth=1
   if(trump){
    angle=code?(entries.length===1?.13:-1.22):.08
    if(!code){layers=Math.max(1,Math.ceil(remaining/3));depth=25}
   }else if(pair){
    angle=node.previousElementSibling?-.07:.05
    if(node.previousElementSibling)depth=7
   }else if(room==='21')angle=i%2?-.08:.08
   const incoming=!trump&&code&&!this.previous?.faces.includes(code)
   const source=room==='durak'&&this.previous?.heldAt.get(code)
   if(code)this.current.playedAt.set(code,pos)
   this.card(code,pos,angle,depth,layers,incoming?delay++*65:-1,source)
  })
  if(room==='poker'||room==='21'){
   const mid=this.locate(host.querySelector(room==='poker'?'.bank':'.cards'))
   const r=room==='poker'?Math.min(this.w*.31,122):Math.min(this.w*.32,105)
   const size=Math.min(25,r*.24)
   const y=mid.y+(room==='poker'?0:-6)
   // These stacks are a visual scale. The centre label always uses the exact server pot.
   const n=clamp(Math.ceil(Math.log2(1+Number(pot||0))*.65),1,10)
   for(const sign of [-1,1]){
    this.disc(sign*(r+size*.7),y+3,size*.82,sign>0?'#3845ac':'#df9041',Math.ceil(n/2))
    this.disc(sign*r,y-2,size,this.chip||(sign>0?'#a22750':'#077568'),n,'chip',
      this.previous&&pot>this.previous.pot?{x:sign*this.w*.47,y:y+22}:null)
   }
  }
 }
 hand(){
  if(!this.fan)return
  const queue=[...(this.previous?.own||[])]
  let stagger=0
  for(const node of this.fan.querySelectorAll('.pc')){
   const code=node.dataset.face,pos=this.locate(node)
   this.current.own.push(code)
   const prevIndex=queue.indexOf(code)
   if(prevIndex!==-1)queue.splice(prevIndex,1)
   if(Math.abs(pos.x)>(this.w+pos.w)/2)continue
   this.current.heldAt.set(code,pos)
   const taken=this.slot.room==='durak'&&this.previous?.playedAt.get(code)
   this.card(code,pos,0,30,1,prevIndex===-1?Math.min(stagger++,7)*50:-1,taken)
  }
 }
 checkers(){
  const {host}=this.slot
  dice(this,host.previousElementSibling)
  const here=new Map()
  for(const node of host.querySelectorAll('.point')){
   const stones=[...node.querySelectorAll('.stone')]
   if(!stones.length)continue
   const piece=stones.at(-1),owner=piece.classList.contains('black')?1:0
   const loc=this.locate(node)
   here.set(node.dataset.a,{num:Number(piece.textContent)||stones.length,owner,stones,loc,start:node.classList.contains('lower')?-1:1})
  }
  const old=this.previous?.points
  const sources=new Map(),bar=this.locate(host.querySelector('.bar'))
  for(const [key,before] of old||[]){
   const after=here.get(key)
   if(!after||after.owner!==before.owner||after.num<before.num)sources.set(before.owner,before.end)
  }
  for(const [key,stack] of here){
   const {loc,start,owner,stones,num}=stack
   const was=old?.get(key)
   const d=Math.min(loc.w*.92,(loc.h-16)/5.04)
   const playback=!was||was.owner!==owner||was.num<num
   for(let j=0;j<stones.length;j++){
    const x=loc.x,y=loc.y+start*(loc.h*.5-d*.5-3-j*(d+1))
    const last=j===stones.length-1
    const from=old&&last&&playback?(sources.get(owner)||bar):null
    this.disc(x,y,d,owner?'#1a2841':'#ffe4b2',last&&num>5?2:1,'stone',from,last&&num>5?num:0)
    stack.end={x,y}
   }
   delete stack.stones
  }
  this.current.points=here
 }
 layout(){
  const {host,room,rev,pot}=this.slot
  if(!host.isConnected||!host.clientWidth||!host.clientHeight)return
  const box=host.getBoundingClientRect()
  const extra=room==='nard'?Math.ceil(box.top+host.clientTop-host.previousElementSibling.getBoundingClientRect().top)+6:0
  const height=this.fan?Math.ceil(this.fan.getBoundingClientRect().bottom-box.top-host.clientTop):host.clientHeight+extra
  this.el.style.top=-extra+'px'
  this.el.style.height=height+'px'
  if(host.clientWidth!==this.w||height!==this.h)this.gl.setSize(host.clientWidth,height,false)
  this.baseH=host.clientHeight;this.fanH=this.fan?.offsetHeight
  this.bounds=this.el.getBoundingClientRect()
  this.w=this.bounds.width;this.h=this.bounds.height
  const cam=this.camera
  cam.left=-this.w/2;cam.right=this.w/2;cam.top=this.h/2;cam.bottom=-this.h/2
  cam.updateProjectionMatrix()
  this.clearModel()
  const key=new T.DirectionalLight(0xffeddb,2.1)
  key.position.set(-1.5,2,2)
  const rim=new T.DirectionalLight(0xaccaff,1.15)
  rim.position.set(1.7,-.5,1.1)
  this.scene.add(key,rim,new T.HemisphereLight(0xf1f6ff,0xd3c7c0,1.54))
  const style=getComputedStyle(document.body)
  const equipped=k=>document.body.classList.contains('wear11'+k)&&style.getPropertyValue('--'+k+'A').trim()
  this.back=equipped('back')||pack[document.body.dataset.pack]||pack.ink
  this.chip=equipped('chip')
  const faces=[...host.querySelectorAll('.pc')].map(e=>e.dataset.face)
  this.current={faces,pot,rev,own:[],heldAt:new Map(),playedAt:new Map()}
  if(room==='uno')this.uno()
  else if(room==='nard')this.checkers()
  else if(room==='city')city(this)
  else if(room==='mafia')mafia(this)
  else{this.cards();this.hand()}
  this.previous=this.current
  this.el.dataset.held=String(this.current.own.length)
  this.el.dataset.revision=String(rev)
  this.el.dataset.cards=String(room==='uno'?1+(this.slot.prev?.length||0):faces.filter(Boolean).length)
  const start=performance.now()
  cancelAnimationFrame(this.frame)
  if(this.slot.calm||this.reduced.matches||document.hidden||this.skipMotion)this.motion.length=0
  const draw=now=>{
   if(this.closed||document.hidden)return
   try{
    // A frame timestamp can precede layout when a move lands mid-frame.
    this.motion=this.motion.filter(fn=>fn(Math.max(0,now-start)))
    this.gl.render(this.scene,this.camera)
    if(this.motion.length)this.frame=requestAnimationFrame(draw)
   }catch(e){this.fail()}
  }
  draw(start)
 }
 resize(force=false){
  if(this.closed||!this.slot)return
  const {host}=this.slot
  if(!force&&this.w===host.clientWidth&&this.baseH===host.clientHeight)return
  try{
   this.skipMotion=true;this.layout()
  }catch{this.fail()}
 }
 update(next){
  const {room,host}=next
  if(this.slot?.host!==host){
   if(this.slot)this.detach()
   this.ob.observe(host)
  }
  if(room!==this.slot?.room)this.previous=null
  this.slot=next
  const ratio=clamp(window.devicePixelRatio||1,1.5,next.calm?1.5:2)
  if(this.gl.getPixelRatio()!==ratio)this.gl.setPixelRatio(ratio)
  const fan=host.closest('#play')?.querySelector(':scope > .hand')
  if(fan!==this.fan){
   this.unbindHand()
   this.fan=fan
   if(fan){
    fan.addEventListener('scroll',this.scroll,{passive:true})
    this.ob.observe(fan)
   }
  }
  host.classList.add('live46')
  if(room==='uno')host.style.setProperty('--swatch46',tint[next.color]||'#fff3bd')
  if(this.el.parentNode!==host)host.append(this.el)
  this.skipMotion=false
  this.layout()
 }
 unbindHand(){
  cancelAnimationFrame(this.scrolling);this.scrolling=0
  if(this.fan){
   this.fan.removeEventListener('scroll',this.scroll)
   this.ob.unobserve(this.fan);this.fan=null
  }
 }
 detach(){
  this.unbindHand()
  this.ob.disconnect()
  this.slot.host.classList.remove('live46')
  this.slot.host.style.removeProperty('--swatch46')
  this.el.remove()
 }
 dispose(){
  this.closed=true
  this.events.abort()
  cancelAnimationFrame(this.frame)
  if(this.slot)this.detach()
  this.clearModel()
  for(const obj of this.shelf.values()){
   obj.map?.dispose()
   obj.dispose()
  }
  this.shelf.clear()
  this.gl.dispose()
  this.gl.forceContextLoss()
 }
}
