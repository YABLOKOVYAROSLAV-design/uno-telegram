// P28. The rendering layer receives view models only. No account or game requests.
import * as T from './three160.js'
export {T}
export const TAU=Math.PI*2, clamp=(n,a,b)=>Math.max(a,Math.min(b,n))
export const fmt=n=>n.toLocaleString('ru-RU')
export const esc=x=>String(x??'').replace(/[<>"'&]/g,c=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&#39;'}[c]))
export const button=(key,title,on=false)=>`<button type="button" data-do="${esc(key)}" aria-pressed="${on}">${esc(title)}</button>`
const v3=(...xyz)=>new T.Vector3(...xyz)
export class World{
 constructor(host,model){
  this.host=host
  this.model=model
  this.stage=host.querySelector('.p45stage')
  this.caption=host.querySelector('.p45caption')
  this.panel=host.querySelector('.p45panel')
  this.rail=host.querySelector('.p45rail')
  this.reduce=matchMedia('(prefers-reduced-motion: reduce)').matches
  const quality=host.querySelector('[data-quality]')?.value||model.quality||'auto'
  this.auto=quality==='auto'
  this.q=this.auto?1:Number(quality)
  this.resolution=Math.min(devicePixelRatio,[1,1.3,1.75,2][this.q])
  this.meter=host.querySelector('.fps46')
  this.now=0
  this.cam=new T.PerspectiveCamera(42,1,.12,430)
  this.focus=v3(0,0,0)
  this.goal=v3(0,0,0)
  this.rot=.48; this.tilt=.64;this.dist=this.zoom=54
  this.min=6;this.max=129
  this.ray=new T.Raycaster()
  this.events=new AbortController()
  this.scene=new T.Scene()
  this.bank=new Map()
  this.ticks=[]
  this.targets=[]
  this.anchors=[]
  this.draws=new Map()
  this.sunset()
 }
 init(){
  const gl=this.gl=new T.WebGLRenderer({alpha:true,antialias:this.q>0,powerPreference:'default'})
  gl.setClearColor(0,0)
  gl.shadowMap.enabled=this.q>=2
  gl.shadowMap.type=T.PCFSoftShadowMap
  gl.shadowMap.autoUpdate=false
  gl.shadowMap.needsUpdate=true
  const el=gl.domElement
  el.setAttribute('aria-label','Панорама 3D. Вращайте одним пальцем, масштабируйте двумя.')
  this.stage.prepend(el)
  this.stage.classList.toggle('p45night',this.model.mode!=='stadium')
  const on=(target,k,callback,options={})=>target.addEventListener(k,callback,{...options,signal:this.events.signal})
  if(this.meter){
   delete this.host.dataset.fps
   const toggle=()=>{
    this.meter.setAttribute('aria-pressed',String(!!this.model.showRate))
    this.meter.textContent=!this.model.showRate?'FPS':this.reduce?'Без анимации':(this.host.dataset.fps||'…')+' FPS'
   }
   toggle()
   on(this.meter,'click',()=>{this.model.showRate=!this.model.showRate;toggle()})
  }
  on(el,'webglcontextlost',e=>{
   e.preventDefault()
   this.lost=true
   el.style.visibility='hidden'
   if(this.caption)this.caption.textContent='Восстанавливаем 3D…'
   clearTimeout(this.recovery)
   this.recovery=setTimeout(()=>{if(!this.dead)this.host.fail()},5000)
  })
  on(el,'webglcontextrestored',()=>{
   clearTimeout(this.recovery)
   if(this.lost&&!this.dead)this.host.rebuild()
  })
  const held=new Map()
  let moved=true,origin
  const gap=()=>{let [a,b]=[...held.values()];return Math.max(2,Math.hypot(a.x-b.x,a.y-b.y))}
  on(el,'pointerdown',e=>{
   el.setPointerCapture(e.pointerId)
   held.set(e.pointerId,{x:e.clientX,y:e.clientY})
   moved=held.size!==1
   origin=[e.clientX,e.clientY]
  })
  on(el,'pointermove',e=>{
   const prev=held.get(e.pointerId)
   if(!prev)return
   const x=e.clientX,y=e.clientY,g=held.size===2?gap():1
   if(Math.hypot(x-origin[0],y-origin[1])>5)moved=true
   if(!moved)return
   held.set(e.pointerId,{x,y})
   if(held.size===2)this.scale(g/gap())
   else if(held.size===1){
    this.rot-=(x-prev.x)*.008
    this.tilt=clamp(this.tilt+(y-prev.y)*.005,this.selected ? .62 : .13,1.48)
   }
   this.dirty=true
  })
  on(el,'pointerup',e=>{
   if(held.has(e.pointerId)&&!moved){
    const r=el.getBoundingClientRect()
    this.ray.setFromCamera({x:(e.clientX-r.left)*2/r.width-1,y:1-(e.clientY-r.top)*2/r.height},this.cam)
    const hit=this.ray.intersectObjects(this.targets,false)[0]
    if(hit)this.act(hit.object.userData.key)
   }
   held.delete(e.pointerId)
  })
  for(const key of ['lostpointercapture','pointercancel'])on(el,key,e=>held.delete(e.pointerId))
  if(this.model.mode!=='foyer')on(el,'wheel',e=>{e.preventDefault();this.scale(Math.exp(clamp(e.deltaY*.001,-.6,.6)))},{passive:false})
  on(this.host,'click',e=>{
   const b=e.target.closest('button[data-do]')
   if(!b)return
   const id=b.dataset.do
   if(id==='+')this.scale(.77)
   else if(id==='-')this.scale(1.3)
   else if(id==='left'||id==='right'){this.rot+=id==='left'?-.42:.42;this.dirty=true}
   else this.act(id)
  })
  this.resize=()=>{
   let w=this.stage.clientWidth,h=this.stage.clientHeight
   if(!w||!h)return
   this.cam.aspect=w/h
   this.cam.updateProjectionMatrix()
   gl.setPixelRatio(this.resolution)
   gl.setSize(w,h,false);this.dirty=true
  }
  this.ob=new ResizeObserver(this.resize);this.ob.observe(this.stage);this.resize()
  on(document,'visibilitychange',()=>{this.restartSample=true;this.dirty=true})
 }
 sunset(night=true,mist=false){
  this.night=night
  this.stage.dataset.light=night?'night':'day'
  this.scene.fog=new T.FogExp2(mist?0x7188a4:night?0x1e355c:0xb1d1e4,mist?.026:night?.007:.006)
  this.scene.add(new T.HemisphereLight(night?0xc6deff:0xfff9ea,night?0x5d668a:0x9ca5c3,night?1.26:1.88))
  const key=new T.DirectionalLight(night?0xffdbbb:0xfff6df,night?1.64:2.1)
  key.position.set(45,50,24);this.scene.add(key)
  if(this.q>=2){
   const radius=this.model.mode==='city'?49:19
   key.castShadow=true
   key.shadow.mapSize.setScalar(this.q===2?1024:2048)
   Object.assign(key.shadow.camera,{left:-radius,right:radius,top:radius,bottom:-radius,near:.5,far:170})
   key.shadow.normalBias=.045;key.shadow.bias=-.0003
  }
 }
 // Bucket by geometry and shader. Thousands of windows share a single draw.
 geom(k){
  if(!this.bank.has(k)){
   const g=k==='box'?new T.BoxGeometry():k==='ball'?new T.SphereGeometry(.5,10,7):
     k==='ring'?new T.TorusGeometry(.5,.019,5,48).rotateX(-Math.PI/2):
     new T.CylinderGeometry(k==='fir'?0:.5,.5,1,k==='fir'?7:20)
   this.bank.set(k,g)
  }
  return this.bank.get(k)
 }
 shape(k,x,y,z,w,h,d,c,ry=0,rz=0,rx=0){
  const light=typeof c==='string'&&c.startsWith('!')
  const key=k+(light?'!':'')
  if(!this.draws.has(key))this.draws.set(key,{k,light,items:[]})
  const m=new T.Matrix4().compose(v3(x,y,z),new T.Quaternion().setFromEuler(new T.Euler(rx,ry,rz,'YXZ')),v3(w,h,d))
  this.draws.get(key).items.push([m,new T.Color(light?c.slice(1):c)])
 }
 box(...args){this.shape('box',...args)}
 cyl(...args){this.shape('cyl',...args)}
 beam(a,b,w,c){
  const start=v3(...a),end=v3(...b),mid=start.clone().lerp(end,.5),v=end.sub(start)
  this.box(mid.x,mid.y,mid.z,w,v.length(),w,c,Math.atan2(-v.z,v.x),-Math.acos(v.y/v.length()))
 }
 bake(){
  for(const {k,light,items} of this.draws.values()){
   const mesh=new T.InstancedMesh(this.geom(k),light?new T.MeshBasicMaterial():new T.MeshLambertMaterial(),items.length)
   items.forEach(([m,c],i)=>{mesh.setMatrixAt(i,m);mesh.setColorAt(i,c)})
   mesh.castShadow=mesh.receiveShadow=this.q>=2&&!light
   this.scene.add(mesh)
  }
  this.draws.clear()
  this.dirty=true
 }
 moving(k,w,h,d,c){
  const obj=new T.Mesh(this.geom(k),new T.MeshBasicMaterial({color:c}))
  obj.scale.set(w,h,d);this.scene.add(obj);return obj
 }
 sign(text,x,y,z,w,h,fg='#fff0c1',bg='#11233b',rotation=0){
  const canvas=document.createElement('canvas')
  canvas.width=512;canvas.height=128
  const ctx=canvas.getContext('2d')
  ctx.fillStyle=bg;ctx.fillRect(0,0,512,128)
  ctx.font='bold 72px sans-serif';ctx.textAlign='center';ctx.textBaseline='middle'
  ctx.fillStyle=fg;ctx.fillText(String(text),256,66,472)
  const tex=new T.CanvasTexture(canvas);tex.colorSpace=T.SRGBColorSpace
  const plate=new T.Mesh(new T.PlaneGeometry(w,h),new T.MeshBasicMaterial({map:tex}))
  plate.position.set(x,y,z);plate.rotation.y=rotation;this.scene.add(plate)
  return [ctx,tex]
 }
 target(key,x,y,z,w,h,d){
  const hit=new T.Mesh(this.geom('box'),new T.MeshBasicMaterial({visible:false}))
  hit.position.set(x,y,z);hit.scale.set(w,h,d);hit.userData.key=key
  hit.updateMatrixWorld();this.targets.push(hit)
 }
 labels(list){
  for(const a of this.anchors)a.el.remove()
  this.pinsMoved=true
  this.anchors=list.map(([label,key,x,y,z])=>{
   const el=document.createElement('button');el.type='button';el.className='p45pin';el.dataset.do=key
   el.textContent=label;this.stage.append(el)
   return {el,point:v3(x,y,z)}
  })
 }
 jump(x,y,z,d,snap=false){
  this.goal.set(x,y,z);this.zoom=clamp(d,this.min,this.max)
  if(snap||this.reduce){this.focus.copy(this.goal);this.dist=this.zoom}
  this.dirty=true
 }
 scale(by){this.zoom=clamp(this.zoom*by,this.min,this.max);this.dirty=true}
 run(){
  this.bake()
  let last=0,start=0,frames=0,fast=0,slow=0
  const draw=ts=>{
   if(this.dead)return
   this.frame=requestAnimationFrame(draw)
   if(this.lost||document.hidden||!this.host.open||!this.stage.clientWidth)return
   if(this.restartSample){last=start=frames=fast=slow=0;this.restartSample=false}
   if(!this.dirty&&(this.reduce||(!this.ticks.length&&this.focus.distanceToSquared(this.goal)<.00001&&Math.abs(this.zoom-this.dist)<.003)))return
   if(!this.dirty&&ts-last<(this.q===0?32:this.q===1&&!this.auto?21:15))return
   const dt=Math.min(.32,(ts-last)/1000);last=ts
   const moving=this.dirty||this.pinsMoved||this.focus.distanceToSquared(this.goal)>.00001||Math.abs(this.zoom-this.dist)>.003
   this.now+=dt;this.dirty=false;this.pinsMoved=false
   const t=this.reduce?1:1-Math.exp(-dt*9)
   this.focus.lerp(this.goal,t);this.dist+=(this.zoom-this.dist)*t
   const r=this.dist*Math.cos(this.tilt)
   this.cam.position.set(Math.sin(this.rot)*r,this.dist*Math.sin(this.tilt),Math.cos(this.rot)*r).add(this.focus)
   this.cam.lookAt(this.focus)
   for(const fn of this.ticks)fn(this.reduce?0:this.now,dt)
   this.gl.render(this.scene,this.cam)
   // City traffic may move every frame while the camera and its HTML labels are still.
   if(moving&&this.anchors.length){
    const w=this.stage.clientWidth,h=this.stage.clientHeight,occupied=[]
    for(const a of this.anchors){
     const p=a.point.clone().project(this.cam),x=(p.x+1)*w/2,y=(1-p.y)*h/2
     const hide=p.z>1||p.z<0||x<58||x>w-58||y<88||y>h-60||occupied.some(([u,v])=>Math.abs(u-x)<120&&Math.abs(v-y)<38)
     if(a.el.hidden!==hide)a.el.hidden=hide
     if(!hide){a.el.style.transform=`translate3d(${x}px,${y}px,0) translate(-50%,-100%)`;occupied.push([x,y])}
    }
   }
   if(this.reduce||!this.ticks.length)return
   if(!start){start=ts;return}
   frames++
   if(ts-start>=1500){
    const fps=frames*1000/(ts-start)
    const value=String(Math.max(1,Math.round(fps)))
    this.host.dataset.fps=value
    if(this.meter&&this.model.showRate)this.meter.textContent=value+' FPS'
    frames=0;start=ts
    // Require consecutive windows before changing the drawing buffer. Never
    // rewrite the user's preset or rebuild the scene while the camera is moving.
    if(this.auto){
     fast=fps>=54?fast+1:0;slow=fps<38?slow+1:0
     const next=clamp(this.resolution+(slow>=2?-.18:fast>=4?.12:0),Math.min(.73,devicePixelRatio),Math.min(1.5,devicePixelRatio))
     if(this.resolution!==next){
      this.resolution=next;fast=slow=0;this.resize()
     }
    }
   }
  }
  draw(performance.now())
 }
 dispose(){
  this.dead=true;clearTimeout(this.recovery);cancelAnimationFrame(this.frame);this.events.abort();this.ob?.disconnect()
  this.labels([])
  const items=new Set(this.bank.values())
  this.scene.traverse(obj=>{
   if(obj.geometry)items.add(obj.geometry)
   if(obj.material){items.add(obj.material);if(obj.material.map)items.add(obj.material.map)}
   if(obj.isInstancedMesh)obj.dispose()
   if(obj.shadow)obj.shadow.dispose()
  })
  for(const t of this.targets)items.add(t.material)
  for(const g of items)g.dispose()
  if(this.gl){this.gl.domElement.remove();this.gl.dispose();this.gl.forceContextLoss()}
 }
}
