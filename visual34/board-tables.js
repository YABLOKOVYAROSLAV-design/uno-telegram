// Orthographic miniatures. All hit targets and accessible text remain in the HTML.
import * as T from './three160.js'

const pi=Math.PI
const ease=t=>1-(1-Math.min(1,Math.max(0,t)))**3
function group(view,x=0,y=0,z=0){
 const g=new T.Group()
 g.position.set(x,y,z);view.scene.add(g)
 return g
}
function box(v,parent,color,x,y,z,w,h,d){
 const m=v.add(parent,v.resource('box',()=>new T.BoxGeometry()),v.basic(color),x,y,z)
 m.scale.set(w,h,d)
 return m
}
function plane(v,parent,mat,x,y,z,w,h){
 const m=v.add(parent,v.resource('plane',()=>new T.PlaneGeometry()),mat,x,y,z)
 m.scale.set(w,h,1)
 return m
}
function coin(v,parent,color,x,y,z,d,h){
 const geo=v.resource('disc',()=>new T.CylinderGeometry(.5,.5,1,32).rotateX(pi/2))
 const m=v.add(parent,geo,v.basic(color),x,y,z)
 m.scale.set(d,d,h)
 return m
}
function dots(g,n){
 const bg=g.createLinearGradient(0,0,96,96)
 bg.addColorStop(0,'#fffef3');bg.addColorStop(1,'#e6d5bd')
 g.fillStyle=bg;g.fillRect(0,0,96,96)
 g.fillStyle=n===1?'#c23641':'#191f32'
 const points=[]
 if(n%2)points.push([0,0])
 if(n>1)points.push([-1,1],[1,-1])
 if(n>3)points.push([-1,-1],[1,1])
 if(n===6)points.push([-1,0],[1,0])
 for(const [x,y] of points){
  g.beginPath();g.arc(48+x*26,48+y*26,n===1?14:9,0,pi*2);g.fill()
 }
}
// A rounded cube, with planar UV coordinates on each of its six faces.
function dieShape(){
 const geo=new T.BoxGeometry(1,1,1,8,8,8)
 const {position,normal}=geo.attributes
 const p=new T.Vector3(),base=new T.Vector3()
 for(let i=0;i<position.count;i++){
  p.fromBufferAttribute(position,i)
  base.copy(p).clampScalar(-.38,.38)
  p.sub(base).normalize()
  normal.setXYZ(i,p.x,p.y,p.z)
  p.multiplyScalar(.12).add(base)
  position.setXYZ(i,p.x,p.y,p.z)
 }
 return geo
}
export function dice(v,row){
 const nodes=[...row.querySelectorAll('.die')]
 const values=nodes.map(node=>Number(node.getAttribute('aria-label')))
 v.current.dice=values
 const roll=v.previous&&(!v.previous.dice?.length||row.closest('.rolling')&&v.previous.rev!==v.slot.rev)
 const info=row.querySelector('.info10')
 const footer=info?v.locate(info):null
 nodes.forEach((node,i)=>{
  // The slot centre is stable even while a 2D roll is in progress.
  const slot=v.locate(node.parentNode)
  const centre=slot.x+(i-(nodes.length-1)/2)*(node.offsetWidth+10)
  const y=footer?footer.y+footer.h/2+21:slot.y
  const n=values[i],sides=[1,2,3].filter(a=>a!==n&&7-a!==n)
  const [a,b]=sides
  const mats=[a,7-a,b,7-b,n,7-n].map(k=>v.material('die'+k,g=>dots(g,k),96,96,true))
  const size=Math.min(node.offsetWidth*.88,slot.w/nodes.length*.72)
  const mesh=v.add(v.scene,v.resource('die',dieShape),mats,centre,y,80)
  mesh.scale.setScalar(size)
  const angle=i%2 ? .1 : -.09
  mesh.rotation.set(.28,-.35,angle)
  v.shade(centre,y,size,size)
  if(roll)v.motion.push(t=>{
   const u=Math.min(1,t/(480+35*i)),k=1-ease(u)
   const bounce=Math.abs(Math.sin(u*pi*2.7))*(1-u)
   mesh.position.set(centre-k*32,y+13*bounce,80+bounce*52)
   mesh.rotation.set(.28+k*pi*2,-.35-k*pi*(i%2?2:-2),angle+.32*k)
   return u<1
  })
 })
}

// Batch the many small windows and details of a miniature into a single draw.
function architecture(v,parent,build){
 const parts=[]
 build((color,x,y,z,w,h,d)=>parts.push([color,x,y,z,w,h,d]))
 const mesh=new T.InstancedMesh(v.resource('box',()=>new T.BoxGeometry()),v.basic('#ffffff'),parts.length)
 const matrix=new T.Matrix4(),ink=new T.Color()
 parts.forEach(([color,x,y,z,w,h,d],i)=>{
  mesh.setMatrixAt(i,matrix.makeScale(w,h,d).setPosition(x,y,z))
  mesh.setColorAt(i,ink.set(color))
 })
 parent.add(mesh)
 v.transient.push(mesh)
}
function district(v,lots){
 const core=v.slot.host.querySelector('.citycore')
 const title=v.locate(core.querySelector('.skybtn')),info=v.locate(core.querySelector('.info10'))
 const top=title.y-title.h/2,bottom=info.y+info.h/2+(core.querySelector('.die')?38:0),space=top-bottom
 if(space<28)return
 const {x,w}=v.locate(core)
 const g=group(v,x,bottom+space*.42,-12)
 g.rotation.set(.53,-.48,0,'XYZ')
 const scale=Math.min((w-10)/183,space/111)
 g.scale.setScalar(scale)
 // 32 blocks correspond to the 32 visible lots. Colored roofs follow the
 // district strip, the gold plinth follows focus and floors follow upgrades.
 architecture(v,g,add=>{
  add('#18243d',0,-4,0,148,6,96)
  add('#207691',0,-1,0,147,1,12)
  for(const z of [-5,5])add('#8bbecb',0,0,z,146,1,1)
  for(const x of [-55,0,55])add('#c3aa82',x,1,0,6,1,16)
  lots.forEach(({color,level,service,on,owner},i)=>{
   const x=(i%8-3.5)*18,z=(Math.floor(i/8)-1.5)*20+(i<16?-6:6)
   const height=level?14+level*6:service?3:6+((i*13)%16)
   add(on?'#ffcd55':owner||'#364357',x,0,z,16,2,18)
   if(on){
    add('#f2ce80',x,height+8,z,1.8,14,1.8)
    add('#ffca49',x+4,height+14,z,9,6,2)
   }
   add(on?'#c6822b':service?'#407961':'#485d78',x,height/2,z,12,height,13)
   add(on?'#ffe9a1':service?'#79bf80':color,x,height,z,13,2,14)
   if(service){
    add('#337c69',x,6,z,5,6,5)
    add('#61c695',x,9,z,4,4,4)
   }else{
    for(let y=4;y<height-1;y+=4){
     add((y+i)%3?'#ffe0a2':'#82c4e0',x,y,z+6.6,9,1.4,.4)
     add('#94c5dc',x+6.1,y,z,.4,1.4,10)
    }
    if(level>0)add('#fff3bf',x,height+3,z,5,4,6)
   }
  })
 })
 if(!v.previous||v.previous.focus!==v.current.focus)v.motion.push(t=>{
  const u=ease(t/580)
  g.rotation.y=-.48-(1-u)*.3
  g.scale.y=scale*(.24+.76*u)
  return u<1
 })
}
function vehicle(v,node,idx,locations){
 const {x,y,w}=v.locate(node),color=getComputedStyle(node).backgroundColor
 const key=node.dataset.car
 v.current.cars.set(key,idx)
 const old=v.previous?.cars?.get(key)
 // Leave custom token artwork visible on its original button.
 if(!node.classList.contains('car9'))return
 const g=group(v,x,Math.max(y+2,-v.h/2+7),30)
 g.scale.setScalar(Math.min(1,w/15))
 g.rotation.set(.35,-.32,0)
 box(v,g,color,0,0,0,15,5,7)
 box(v,g,'#162a42',-1,3,0,8,3,6)
 box(v,g,color,-1,5,0,9,1.3,7)
 box(v,g,'#ffecbb',7,1,3.5,2,2,1)
 for(const dx of [-4.6,4.6])coin(v,g,'#11101f',dx,-2.5,3.3,4.6,2)
 if(old==null||idx===old)return
 const steps=(idx-old+locations.length)%locations.length
 const path=Array.from({length:steps>12?1:steps},(_,i)=>locations[(old+i)%locations.length])
 path.push({x,y:g.position.y})
 v.motion.push(t=>{
  const u=Math.min(1,t/Math.min(900,170+path.length*76)),f=u*(path.length-1)
  const j=Math.min(Math.floor(f),path.length-2),a=path[j],b=path[j+1]
  g.position.set(a.x+(b.x-a.x)*(f-j),a.y+(b.y-a.y)*(f-j)+Math.sin(pi*(f-j))*2,30)
  g.rotation.z=.14*Math.sin(f*pi)
  return u<1
 })
}
export function city(v){
 const {host}=v.slot
 const cells=[...host.querySelectorAll('.lot')]
 const lots=cells.map(cell=>({
  ...v.locate(cell),color:cell.style.getPropertyValue('--g'),
  on:cell.classList.contains('on'),service:cell.classList.contains('service10'),
  owner:cell.style.boxShadow.match(/rgb\([^)]+\)/)?.[0],
  level:cell.querySelector('.tower9')?Number(cell.querySelector('em:last-of-type')?.textContent)||0:0
 }))
 v.current.cars=new Map()
 v.current.focus=lots.findIndex(l=>l.on)
 v.current.levels=lots.map(l=>l.level)
 district(v,lots)
 cells.forEach((cell,i)=>{
  const {x,y,w,h,level,color}=lots[i]
  if(level){
   const high=Math.min(h*.68,5+level*4),g=group(v,x-w*.4,y-h*.39,8)
   g.rotation.set(.25,-.54,0)
   box(v,g,'#486783',0,high/2,0,6,high,6)
   box(v,g,color,0,high,0,7,2,7)
   for(let j=0;j<level;j++)box(v,g,'#ffeabd',0,high*(j+.45)/level,3.1,4,1,.4)
   if(v.previous?.levels[i]<level)v.motion.push(t=>{
    g.scale.y=.1+.9*ease(t/420)
    return t<420
   })
  }
  for(const token of cell.querySelectorAll('[data-car]'))vehicle(v,token,i,lots)
 })
 dice(v,host.querySelector('.citycore'))
}

const roles={maf:['Мафия','#e95c6b'],doc:['Доктор','#49d6aa'],com:['Комиссар','#71bafa'],civ:['Мирный','#ffd58a']}
function backdrop(g,w,h,day){
 const sky=g.createLinearGradient(0,0,0,h)
 sky.addColorStop(0,day?'#4c8db2':'#151333')
 sky.addColorStop(.52,day?'#ffcd92':'#915279')
 sky.addColorStop(1,day?'#734654':'#251936')
 g.fillStyle=sky;g.fillRect(0,0,w,h)
 if(!day)for(let i=1;i<=53;i++){
  g.fillStyle='#ffedcd';g.fillRect((i*167)%w,(i*i*73)%(h*.42),i%3+1,i%3+1)
 }
 g.fillStyle='#ffebae';g.beginPath();g.arc(w*.83,h*.2,h*.11,0,pi*2);g.fill()
 if(!day){g.fillStyle=sky;g.beginPath();g.arc(w*.852,h*.17,h*.1,0,pi*2);g.fill()}
}
function plate(g,w,h,{label,dead,role,me}){
 const [title,color]=roles[role]||['',me?'#80ffdb':'#f6dab1']
 g.fillStyle=dead?'#242437':'#17172a'
 g.beginPath();g.roundRect(2,2,w-4,h-4,17);g.fill()
 g.lineWidth=4;g.strokeStyle=color;g.stroke()
 g.fillStyle=dead?'#a6a4b9':'#ffffff'
 g.font='bold 35px sans-serif'
 g.fillText(label,w/2,title?h*.3:h*.51,w-17)
 if(title){
  g.fillStyle=color;g.font='bold 30px sans-serif'
  g.fillText((dead?'× ':'')+title,w/2,h*.73,w-17)
 }
}
export function mafia(v){
 const {stage,seats}=v.slot,day=stage==='day',w=v.w,h=v.h
 const sky=v.material('sky'+stage,(g,w,h)=>backdrop(g,w,h,day),800,360)
 plane(v,v.scene,sky,0,0,-200,w,h)
 const skyline=group(v,0,-h*.08,-120)
 architecture(v,skyline,add=>{
  for(let i=0;i<24;i++){
   const x=(i-11.5)*w/23,d=w/23,high=(.13+(i*19%23)*.01)*h
   add(day?'#5c687e':'#262341',x,high/2,0,d*.95,high,9)
   add(day?'#665966':'#201c3a',x,high,0,d,3,11)
   if(i%4===0)add('#c28f79',x,high+5,0,2,10,2)
   for(let y=4;y<high-4;y+=7)for(const side of [-1,1]){
    if((i+y+side)%3)add(day?'#b4d7da':'#ffc781',x+side*d*.21,y,5,d*.19,3,1)
   }
  }
 })
 const table=group(v,0,-.065*h,-45)
 table.rotation.x=-.8;table.scale.y=h/w*1.02
 coin(v,table,'#28141f',0,0,0,w*.95,13)
 coin(v,table,'#ba8b57',0,0,7,w*.93,3)
 coin(v,table,day?'#265559':'#522948',0,0,9,w*.91,3)
 const rim=v.resource('rim',()=>new T.TorusGeometry(1,.007,6,64))
 const line=v.add(table,rim,v.basic('#e7c393'),0,0,11)
 line.scale.setScalar(w*.3)
 const rowSize=Math.ceil(seats.length/2),step=w/(rowSize+.46)
 const size=Math.min(step*.83,h*.35,82),d=Math.min(size*.45,h*.137)
 v.current.votes=seats.map(s=>s.votes)
 v.current.stage=stage
 seats.forEach((s,i)=>{
  const far=i<rowSize,n=far?rowSize:seats.length-rowSize
  const x=(i-(far?0:rowSize)-(n-1)/2)*step
  const curve=(x/w)**2
  const y=h*(far ? .205-curve*.29 : -.28+curve*.14)
  const actor=group(v,x,y,30),col=roles[s.role]?.[1]||(s.me?'#65e7d2':day?'#313858':'#74619a')
  actor.rotation.x=.22
  coin(v,actor,'#382441',0,-d*.13,0,d*1.36,d*.4).rotation.x=-.95
  coin(v,actor,s.dead?'#787786':'#eec582',0,0,0,d*1.3,d*.22).rotation.x=-.95
  if(!s.dead){
   const body=v.resource('pawn',()=>new T.CylinderGeometry(.25,.55,.85,16))
   const cloak=v.add(actor,body,v.basic(col),0,d*.45,0)
   cloak.scale.setScalar(d)
   const head=v.add(actor,v.resource('head',()=>new T.SphereGeometry(.38,16,10)),v.basic('#ffe1ac'),0,d*1.11,0)
   head.scale.setScalar(d)
   coin(v,actor,'#281e35',0,d*1.33,0,d,d*.12).rotation.x=-pi/2
   coin(v,actor,col,0,d*1.49,0,d*.63,d*.26).rotation.x=-pi/2
  }
  const key=JSON.stringify([s.label,s.role,s.me,s.dead])
  const mat=v.material('name'+key,(g,w,h)=>plate(g,w,h,s),192,86)
  mat.transparent=true
  plane(v,v.scene,mat,x,y-d*.68,64,size,size*.44)
  if(s.votes&&!s.dead){
   const badge=group(v,x+d*.55,y+d*.85,75)
   coin(v,badge,'#9b3947',0,0,0,d*.95,4)
   const number=v.material('vote'+s.votes,(g,w,h)=>{
    g.font='bold 75px sans-serif';g.fillStyle='#ffffff';g.fillText(String(s.votes),w/2,h*.55)
   },96,96)
   number.transparent=true
   plane(v,badge,number,0,0,3,d*.87,d*.87)
   if(s.votes!==v.previous?.votes[i])v.motion.push(t=>{
    badge.scale.setScalar(.3+.7*ease(t/350))
    return t<350
   })
  }
  if(v.previous?.stage!==stage)v.motion.push(t=>{
   const u=ease((t-i*21)/380)
   actor.position.y=y-(1-u)*d*.74
   actor.rotation.y=(1-u)*pi*.55
   return u<1
  })
 })
}
