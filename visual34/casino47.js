// Orthographic inserts for the existing casino surfaces. The HTML underneath
// keeps its original hit areas, keyboard navigation, pay tables and announcements.
import * as T from './three160.js'

const surfaces={dice:'.dice18',mine:'.mine13',flight:'.sky13',slots:'.reels13',plinko:'.plinko13'}
const styles=`
#stage13 .surface47{position:relative;isolation:isolate;border-radius:14px;overflow:hidden;background:radial-gradient(ellipse at 42% 5%,#185748,#082a28 58%,#07191d)!important}
#stage13 .sky13.surface47{background:linear-gradient(165deg,#031620,#105359 58%,#ffa758)!important}
#stage13 .surface47 canvas.casino47{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:1}
#stage13 .surface47 :is(.d18,.reel13,.plane13),#stage13 .surface47>i,#stage13 .sky13.surface47>svg,#stage13 .surface47>.ball13:not(.carry47){opacity:0}
#stage13 .surface47 :is(small,strong,.pockets13){z-index:2}
#stage13 .sky13.surface47 small{color:#ffffef}
#stage13 .mine13.surface47{counter-reset:stone47}
#stage13 .mine13.surface47 .tile13{counter-increment:stone47;position:relative;z-index:2;transform:none;box-shadow:none;background:none;border:0;color:transparent;font-size:0;animation:none}
#stage13 .mine13.surface47 button.tile13:before{content:counter(stone47);position:absolute;top:10%;left:10%;font:600 10px sans-serif;color:#d4ede1}
#stage13 .mine13.surface47 button.tile13:after{content:none}
#stage13 .mine13.surface47 button.tile13:is(:hover,:active,:focus-visible){box-shadow:inset 0 0 0 3px #ffe3a2;background:#fff2}
`
const gold=0xe6a848,ivory=0xfff0cc,emerald=0x16b789,graphite=0x102329
const pi=Math.PI,tau=2*pi
const ease=t=>1-(1-t)**3
const point=(x,y,z=0)=>new T.Vector3(x,y,z)
const clamp=x=>Math.min(1,Math.max(0,x))

function texture(w,h,paint){
 const c=document.createElement('canvas')
 c.width=w;c.height=h
 const g=c.getContext('2d')
 paint(g)
 const t=new T.CanvasTexture(c)
 t.colorSpace=T.SRGBColorSpace
 return t
}

// Rounded solids with continuous normals on the corners.
function block(w,h,d,r){
 const geo=new T.BoxGeometry(w,h,d,8,8,8)
 const {position:p,normal:n}=geo.attributes
 const lim=point(w/2-r,h/2-r,d/2-r),low=lim.clone().negate()
 for(let i=0;i<p.count;i++){
  const v=point().fromBufferAttribute(p,i),base=v.clone().clamp(low,lim)
  const normal=v.sub(base).normalize()
  n.setXYZ(i,normal.x,normal.y,normal.z)
  base.addScaledVector(normal,r)
  p.setXYZ(i,base.x,base.y,base.z)
 }
 return geo
}

function group(parent,x=0,y=0,z=0){
 const o=new T.Group()
 parent.add(o);o.position.set(x,y,z)
 return o
}

// One resource pool per layout; rebuild only when the surface or data change.
class Art{
 constructor(){
  this.assets=new Map()
  this.scene=new T.Scene()
  this.scene.add(new T.HemisphereLight(0xfff8ec,0x829eaf,1.52))
  const key=new T.DirectionalLight(0xfff0cf,1.95),rim=new T.DirectionalLight(0xa6efff,1.5)
  key.position.set(-4,7,5);rim.position.set(6,1,-2)
  this.scene.add(key,rim)
 }
 asset(id,build){
  if(!this.assets.has(id))this.assets.set(id,build())
  return this.assets.get(id)
 }
 material(c){
  if(c.isMaterial)return c
  return this.asset('m'+c,()=>new T.MeshPhongMaterial({color:c,specular:0x665b43,shininess:35}))
 }
 mesh(parent,geo,c,x=0,y=0,z=0){
  const m=new T.Mesh(geo,this.material(c))
  m.position.set(x,y,z);parent.add(m)
  return m
 }
 ball(parent,c,r,x,y,z){
  const o=this.mesh(parent,this.asset('ball',()=>new T.SphereGeometry(1,20,12)),c,x,y,z)
  o.scale.setScalar(r)
  return o
 }
 loop(parent,c,r,width,x,y,z){
  return this.mesh(parent,this.asset('ring'+[r,width],()=>new T.TorusGeometry(r,width,6,56)),c,x,y,z)
 }
 box(parent,c,w,h,d,r,x,y,z){
  return this.mesh(parent,this.asset('box'+[w,h,d,r],()=>block(w,h,d,r)),c,x,y,z)
 }
 shadow(parent,w,h,x,y,z){
  const map=this.asset('shade',()=>texture(64,64,g=>{
   const grad=g.createRadialGradient(32,32,1,32,32,32)
   grad.addColorStop(0,'#000d');grad.addColorStop(.58,'#0007');grad.addColorStop(1,'#0000')
   g.fillStyle=grad;g.fillRect(0,0,64,64)
  }))
  const mat=this.asset('shadeMat',()=>new T.MeshBasicMaterial({map,transparent:true,depthWrite:false}))
  const o=this.mesh(parent,this.asset('plane',()=>new T.PlaneGeometry()),mat,x,y,z)
  o.scale.set(w,h,1)
  return o
 }
 dispose(){
  for(const a of this.assets.values())a.dispose()
  this.assets.clear()
  this.scene.clear()
 }
}

// All surfaces use 14 world units horizontally. Positive Z faces the viewer.
function dice(a,h,s){
 const size=Math.min(3.55,h*.48)
 for(const [i,c] of [gold,0x6ab69c].entries()){
  const rim=a.loop(a.scene,c,6.54-i*.18,.022,0,0,-3)
  rim.scale.y=h/14*.92
 }
 const dots=[[],[4],[0,8],[0,4,8],[0,2,6,8],[0,2,4,6,8],[0,2,3,5,6,8]]
 const faces=[[0,0],[0,pi/2],[pi/2,0],[-pi/2,0],[0,-pi/2],[0,pi]]
 const pieces=[-1,1].map((sign,i)=>{
  const die=group(a.scene)
  die.scale.setScalar(size)
  const body=a.box(die,i?0x0c5d54:ivory,1,1,1,.115,0,0,0)
  const result=s.path[i]
  if(result){
   faces.forEach(([rx,ry],j)=>{
    const face=group(body)
    face.rotation.set(rx,ry,0)
    for(const k of dots[j+1]){
     const pip=a.ball(face,i?0xffd685:0x112732,.077,(k%3-1)*.242,(Math.floor(k/3)-1)*.242,.496)
     pip.scale.z=.018
    }
   })
   const [rx,ry]=faces[result-1]
   body.rotation.set(-rx,-ry,0)
  }else{
   // Unrolled dice carry a crest, never an illustrative numerical result.
   a.loop(body,gold,.285,.019,0,0,.5)
   const crest=a.mesh(body,a.asset('crest',()=>new T.OctahedronGeometry(.2)),i?gold:0x086054,0,0,.5)
   crest.scale.set(.74,1,.28)
  }
  const shade=a.shadow(a.scene,size*1.86,size*1.2,sign*size*.8,-size*.42,-2.8)
  return t=>{
   const k=ease(t),jump=Math.abs(Math.sin(t*pi*2))*(1-t)
   die.position.set(sign*size*(.76+.18*(1-k)),jump*h*.22,0)
   die.rotation.set(-.31+(1-k)*tau,sign*(.36+(1-k)*tau),sign*(.13+.48*(1-k)))
   shade.scale.y=size*(1.2-jump*.55)
  }
 })
 return elapsed=>{
  pieces.forEach((f,i)=>f(clamp(elapsed/(540+i*100))))
  return elapsed<640
 }
}

// Independent hand-painted reel symbols, in the same order as icons13.
// A single repeating strip wraps each physical drum.
function symbol(g,id){
 const path=(d,c)=>{
  const p=new Path2D(d)
  g.fillStyle=c;g.fill(p);g.stroke(p)
 }
 const dot=(x,y,r,c)=>{
  g.beginPath();g.arc(x,y,r,0,tau);g.fillStyle=c;g.fill();g.stroke()
 }
 g.lineJoin='round';g.strokeStyle='#53341c';g.lineWidth=3
 switch(id){
  case 0:
   path('M-25 16Q-11 0 5 -34L13 -37Q18 -8 24 11L17 16L8 -24L-16 20Z','#36965a')
   path('M7 -33Q-9 -52 -37 -27Q-9 -18 7 -33Z','#29b56c')
   dot(-20,20,19,'#ec3143');dot(20,14,20,'#ce1440')
   g.lineWidth=.1;dot(-25,13,5,'#fff');dot(14,7,5,'#fff')
   break
  case 1:
   dot(0,-32,9,'#ffb838');dot(0,30,11,'#eb9021')
   path('M-37 25Q-28 15 -26 -4Q-24 -30 0 -30Q24 -30 26 -4Q28 15 37 25Z','#ffba21')
   path('M-38 20H38V29H-38Z','#ffdb62')
   g.lineWidth=.1;path('M-18 12Q-19 -15 -3 -20L-9 12Z','#fff2ab')
   break
  case 2:
   path('M-43 -13L-23 -34H23L43 -13L0 39Z','#26bee1')
   path('M-43 -13H43L23 -34L0 -13L-23 -34Z','#91f3ff')
   path('M-18 -13L0 39L18 -13Z','#77d8ff')
   break
  case 3:
   path('M4 -16Q17 -50 39 -44Q35 -14 4 -16Z','#1baf61')
   path('M-43 23Q-32 19 -31 2C-26 -21 3 -30 21 -20Q27 -17 34 -24Q42 -24 39 -15Q34 -9 33 2C26 29 -6 34 -24 30Q-45 38 -43 23Z','#ffdc2f')
   g.lineWidth=.1;path('M-25 12Q-12 -22 13 -15Q-10 -9 -25 12Z','#fffde3')
   break
  case 4:
   path('M0 -43L13 -14L44 -12L21 10L28 42L0 25L-28 42L-21 10L-44 -12L-13 -14Z','#ffb11a')
   g.lineWidth=.1;path('M0 -34L0 0L-32 -9L-10 -11Z','#fff7a4')
   break
  case 5:
   path('M-3 -4Q-1 20 -15 39H-6Q5 26 3 -4Z','#067548')
   for(let i=0;i<4;i++){
    path('M0 0C-41 -25 -13 -50 0 -34C13 -50 41 -25 0 0Z','#23bb65')
    g.rotate(pi/2)
   }
   break
  default:
   g.textAlign='center';g.fillStyle='#956120';g.font='900 41px sans-serif';g.fillText('P28',0,14)
 }
}

function slots(a,h,s){
 const radius=h*.81,step=tau/6
 const map=a.asset('strip',()=>texture(192,1152,g=>{
  g.fillStyle='#ffefd2';g.fillRect(0,0,192,1152)
  for(let i=0;i<6;i++){
   g.save();g.translate(96,96+i*192)
   g.scale(Math.min(1.6,h*.31),1.53)
   symbol(g,s.path.length?i:-1)
   g.restore()
  }
 }))
 const paper=a.asset('drum',()=>new T.MeshPhongMaterial({map,specular:0x44341e,shininess:11}))
 const drum=a.asset('cylinder',()=>{
  const geometry=new T.CylinderGeometry(radius,radius,4.14,72,1,true)
  const {uv}=geometry.attributes
  for(let i=0;i<uv.count;i++)uv.setXY(i,uv.getY(i),1-uv.getX(i))
  return geometry
 })
 const reels=[-1,0,1].map((i,j)=>{
  // Cylinder UVs circle the Y axis. Turn the drum on its side and
  // rotate the artwork a quarter turn on the texture itself.
  const roll=group(a.scene,i*4.68,0,0)
  const mesh=a.mesh(roll,drum,paper)
  mesh.rotation.z=-pi/2
  for(const sign of [-1,1]){
   const edge=a.loop(a.scene,gold,radius,.087,i*4.68+sign*2.122,0,0)
   edge.rotation.y=pi/2
  }
  return t=>{roll.rotation.x=-step*((s.path[j]??0)+.5)+(1-t)**2*tau*(2+j)}
 })
 for(const sx of [-1,1]){
  const marker=a.mesh(a.scene,a.asset('marker',()=>new T.ConeGeometry(.25,.42,4)),gold,6.8*sx,0,radius+.06)
  marker.rotation.z=sx*pi/2
 }
 return elapsed=>{
  reels.forEach((f,i)=>f(clamp(elapsed/(650+260*i))))
  return elapsed<1170
 }
}

function mine(a,h,s){
 const w=3.5,d=h/4
 const diamond=a.asset('diamond',()=>new T.OctahedronGeometry(1,0))
 const facets=a.asset('facets',()=>new T.MeshPhongMaterial({flatShading:true,color:0x5cffe3,emissive:0x00353a,specular:0xffffff}))
 let latest
 for(let i=0;i<16;i++){
  const x=(i%4-1.5)*w,y=(1.5-Math.floor(i/4))*d
  const tile=group(a.scene,x,y,0)
  const open=s.path.includes(i),last=i===s.path.at(-1),trap=s.lost&&last
  const c=trap?0xa3302c:open?0x086758:0x21444a
  a.box(tile,graphite,w-.24,d-.28,.42,.18,0,-.08,-.32)
  a.box(tile,c,w-.27,d-.38,.46,.21,0,.074,0)
  a.shadow(tile,2.4,1.3,0,-.42,.24)
  const item=group(tile,0,.12,.43)
  if(!open){
   // Identical sealed stones. No possible trap map is sent to this view.
   a.loop(item,0xb2874c,.62,.053,0,0,0)
   const stone=a.mesh(item,diamond,0x18927d)
   stone.scale.set(.32,.45,.28)
   continue
  }
  if(trap){
   a.ball(item,0xff5846,.86,0,0,.18)
   for(const direction of [-1,1]){
    const slash=a.box(item,ivory,.18,1.1,.19,.075,0,0,1.02)
    slash.rotation.z=direction*pi/4
   }
  }else{
   const gem=a.mesh(item,diamond,facets,0,0,.36)
   gem.rotation.set(.32,.61,.09)
   gem.scale.set(1.22,1.12,1)
   a.loop(item,gold,.99,.05,0,0,-.07)
  }
  if(last)latest=item
 }
 return elapsed=>{
  if(!latest)return false
  const k=clamp(elapsed/370)
  latest.scale.setScalar(.3+.7*ease(k)+.18*Math.sin(k*pi))
  latest.rotation.y=-pi*(1-ease(k))
  return k<1
 }
}

function flight(a,h,s){
 const sky=a.scene
 const stage=n=>point((n-3)*1.78,(n-3)*.111*h,.23)
 // Layered ridges seen below the route.
 for(let i=0;i<22;i++){
  const distance=i%2
  const mountain=a.mesh(sky,a.asset('peak',()=>new T.ConeGeometry(1,1,6)),
   distance?0x195152:0x0b3035,-7+i*.67,-h*.5,-4-distance)
  mountain.scale.set(1.9,h*(.12+distance*.21+.21*(1+Math.sin(i*21.4))*.5),1)
  mountain.rotation.y=.28*i
 }
 const stars=[]
 for(let i=1;i<=53;i++)stars.push(6.88*Math.sin(7.23*i),h*(.15+.32*Math.sin(i*2.9)),-3)
 const starGeo=a.asset('stars',()=>{
  const geo=new T.BufferGeometry()
  geo.setAttribute('position',new T.Float32BufferAttribute(stars,3))
  return geo
 })
 sky.add(new T.Points(starGeo,a.asset('light',()=>new T.PointsMaterial({color:ivory,size:1.55}))))
 const n=s.path.length
 for(let i=1;i<=6;i++){
  const pos=stage(i),prior=stage(i-1),hit=i===n&&s.lost
  const c=hit?0xfe6551:i<=n?0x62ffd2:gold
  for(let j=1;j<=4;j++){
   const p=prior.clone().lerp(pos,j/5)
   a.ball(sky,c,.042,p.x,p.y,-.35)
  }
  const hoop=a.loop(sky,c,.22,.047,pos.x,pos.y,-.35)
  hoop.rotation.y=-.16
  if(i<=n)a.ball(sky,c,.125,pos.x,pos.y,-.33)
 }
 const craft=group(sky)
 // A small twin-winged propeller plane with an enamel fuselage.
 const plane=group(craft)
 plane.rotation.x=.59
 const hull=a.ball(plane,ivory,1,0,0,0)
 hull.scale.set(1.01,.26,.26)
 a.ball(plane,0x12626c,.25,.06,.148,0).scale.x=.41
 a.box(plane,emerald,.55,.13,2.9,.062,.1,-.07,0)
 a.box(plane,emerald,.54,.11,2.56,.052,.09,.39,0)
 for(const sign of [-1,1])a.box(plane,gold,.045,.48,.06,.02,.1,.16,sign*.91)
 a.box(plane,gold,.28,.085,1.22,.04,-.73,.02,0)
 const fin=a.box(plane,emerald,.38,.38,.09,.04,-.76,.18,0)
 fin.rotation.z=.38
 for(const sign of [-1,1])a.box(plane,gold,.56,.14,.12,.052,.1,-.05,sign*1.19)
 a.ball(plane,gold,.18,.96,0,0)
 const prop=a.box(plane,0xafd9d7,.08,1.12,.13,.04,1.04,0,0)
 const danger=group(craft)
 a.ball(danger,0xe04436,.53,0,0,0)
 a.loop(danger,0xffac56,.64,.065,0,0,.12)
 for(const dir of [-1,1])a.box(danger,ivory,.105,.63,.1,.047,0,0,.54).rotation.z=dir*pi/4
 const scale=Math.min(1.37,h*.158)
 craft.scale.setScalar(scale)
 craft.rotation.z=Math.atan2(h*.111,1.78)
 return elapsed=>{
  const k=clamp(elapsed/545)
  const pos=stage(Math.max(0,n-1)).lerp(stage(n),ease(k))
  craft.position.copy(pos);craft.position.y+=Math.sin(pi*k)*.32
  plane.rotation.x=.59+Math.sin(k*pi)*.43
  prop.rotation.x=k*4*tau+.3
  danger.visible=!!s.lost&&k>=.9
  plane.visible=!danger.visible
  return k<1
 }
}

function plinko(a,h,s){
 // Native pocket labels stay above the glass. Their centres are 1 unit apart.
 const pegs=[]
 for(let row=0;row<12;row++){
  for(let j=0;j<row+3;j++)pegs.push(point(j-(row+2)/2,(.46-.069*row)*h,0))
 }
 const stamp=(id,geo,c,dy,z)=>{
  const mesh=a.asset(id,()=>new T.InstancedMesh(a.asset(id+'Geo',geo),a.material(c),pegs.length))
  const matrix=new T.Matrix4()
  pegs.forEach((v,i)=>mesh.setMatrixAt(i,matrix.makeTranslation(v.x,v.y+dy,z)))
  a.scene.add(mesh)
 }
 stamp('collars',()=>new T.SphereGeometry(.182,10,7),graphite,-.066,-.12)
 stamp('pegs',()=>new T.SphereGeometry(.14,12,8),gold,0,0)
 const balls=[]
 return (elapsed,drops)=>{
  while(balls.length<drops.length){
   const b=group(a.scene)
   a.ball(b,0x6affd7,.259,0,0,.34)
   a.ball(b,ivory,.064,-.09,.097,.57)
   a.shadow(b,.98,.63,.042,-.13,.01)
   balls.push(b)
  }
  balls.forEach((b,index)=>{
   const drop=drops[index]
   b.visible=!!drop
   if(!drop)return
   // The HTML fall has 26 equally spaced keyframes, two per row.
   const segment=clamp(elapsedFor(drop)/1700)*25
   const row=Math.min(11,Math.floor(Math.max(0,segment-1)/2))
   const t=clamp((segment-1)/2-row)
   const left=drop.path.slice(0,row).reduce((x,bit)=>x+bit-.5,0)
   // A deflection at the peg gives horizontal velocity, then gravity
   // accelerates the ball into the next peg (or the final pocket).
   const x=left+(drop.path[row]-.5)*Math.min(1,Math.sqrt(t*1.6))
   const y=segment<1?.54-.046*segment**2:.494-row*.069-(row===11?.149:.069)*t**2
   b.position.set(x,y*h,0)
  })
  return !!drops.length
 }
}

const draw={dice,mine,slots,flight,plinko}
const elapsedFor=event=>performance.now()-event.start

export class Casino47{
 constructor(fail){
  this.fail=fail
  this.gl=new T.WebGLRenderer({alpha:true,antialias:true,powerPreference:'low-power'})
  this.el=this.gl.domElement
  this.el.className='casino47'
  this.el.setAttribute('aria-hidden','true')
  this.style=document.createElement('style')
  this.style.textContent=styles
  document.head.append(this.style)
  this.camera=new T.OrthographicCamera(-7,7,1,-1,.1,100)
  this.camera.position.z=30
  this.drops=[]
  this.events=new AbortController()
  const opts={signal:this.events.signal}
  this.reduced=matchMedia('(prefers-reduced-motion: reduce)')
  this.reduced.addEventListener('change',()=>this.paint(),opts)
  this.ob=new ResizeObserver(()=>this.paint())
  document.addEventListener('visibilitychange',()=>this.paint(),opts)
  this.el.addEventListener('webglcontextlost',event=>{
   event.preventDefault()
   this.lost=true
   this.detach()
   this.timeout=setTimeout(()=>this.fail(),3500)
  },opts)
  this.el.addEventListener('webglcontextrestored',()=>{
   clearTimeout(this.timeout)
   this.lost=false
   this.paint()
  },opts)
 }
 detach(){
  cancelAnimationFrame(this.frame)
  this.target?.classList.remove('surface47')
  this.el.remove()
 }
 update(state){
  const target=state.host.querySelector(surfaces[state.mode])
  if(!target)return this.fail()
  const previous=this.state
  const switched=previous?.mode!==state.mode
  const fresh=!switched&&previous.rev!==state.rev
  const different=switched||String(previous.path)!==String(state.path)||previous.lost!==state.lost
  const changed=target!==this.target
  if(changed){
   this.detach()
   this.ob.disconnect()
   this.target=target
   // Balls already in flight have their own native timelines. On a
   // mid-drop switch keep them visible all the way to their pockets.
   if(state.mode==='plinko'){
    for(const ball of target.querySelectorAll('.ball13'))ball.classList.add('carry47')
   }
   this.ob.observe(target)
  }
  this.state=state
  if(switched)this.drops=[]
  const oneShot=state.mode==='dice'||state.mode==='slots'
  this.dirty ||= switched||(different&&state.mode!=='plinko')
  if(fresh||switched){
   const play=fresh&&state.path.length&&(different||oneShot||state.mode==='plinko')
   this.start=play?performance.now():-Infinity
   if(play&&state.mode==='plinko')this.drops.push({path:state.path,start:this.start})
  }
  if(changed||switched||fresh||different)this.paint()
 }
 paint(){
  cancelAnimationFrame(this.frame)
  if(this.disposed||this.lost||document.hidden||!this.target?.isConnected)return
  try{
   const {clientWidth:w,clientHeight:h}=this.target
   if(!w||!h)return
   const calm=this.state.calm||this.reduced.matches||document.body.matches('.low,[data-level=eco]')
   const dpr=Math.min(devicePixelRatio,calm||navigator.connection?.saveData?1.25:2,Math.sqrt(640000/(w*h)))
   if(w!==this.width||h!==this.height||this.dpr!==dpr||this.dirty){
    this.width=w;this.height=h;this.dpr=dpr;this.dirty=false
    this.gl.setPixelRatio(dpr)
    this.gl.setSize(w,h,false)
    const height=14*h/w
    this.camera.top=height/2;this.camera.bottom=-height/2
    this.camera.updateProjectionMatrix()
    this.art?.dispose()
    this.art=new Art()
    this.animate=draw[this.state.mode](this.art,height,this.state)
   }
   this.drops=calm?[]:this.drops.filter(drop=>elapsedFor(drop)<1700)
   const moving=this.animate(calm?Infinity:performance.now()-this.start,this.drops)
   this.gl.render(this.art.scene,this.camera)
   if(this.el.parentNode!==this.target)this.target.append(this.el)
   this.target.classList.add('surface47')
   if(this.el.dataset.revision!==String(this.state.rev))this.el.dataset.revision=this.state.rev
   if(this.el.dataset.mode!==this.state.mode)this.el.dataset.mode=this.state.mode
   if(this.el.dataset.moving!==String(moving))this.el.dataset.moving=String(moving)
   if(moving)this.frame=requestAnimationFrame(()=>this.paint())
  }catch(error){console.warn('P28 Casino 3D',error);this.fail()}
 }
 dispose(){
  if(this.disposed)return
  this.disposed=true
  clearTimeout(this.timeout)
  this.events.abort()
  this.ob.disconnect()
  this.detach()
  this.style.remove()
  this.art?.dispose()
  this.gl.dispose()
  if(!this.lost)this.gl.forceContextLoss()
 }
}
