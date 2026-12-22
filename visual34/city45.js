import {World,T,esc,button as b,fmt,TAU} from './orbit45.js'

const colors=['#68ffce','#ffc069','#8cccff','#ff827d']
const centers=[[-26,0],[0,0],[0,-26],[-26,-26],[-26,26],[34,-26],[34,0],[0,26],[34,26]]
const accents=['#ebba84','#ffc66c','#8adfff','#ff8a65','#ed90e9','#76efde','#9acaef','#ffce7e','#64e9be']
const dark=0x203344,white=0xe0e7e8,gold='!#ffcf83'
const keyOf=f=>f.id?'f'+f.id:'s'+f.kind
const name=f=>f.plan?.brand||f.name
const types=['Фундамент','Каркас','Фасад','Освещение','Открытие']
export class City extends World{
 build(){
  this.state=this.model.read()
  const S=this.state
  this.zones=[...S.city.zones,'Госзаказы','Штаб-квартиры']
  this.towers=S.city.joint?.towers||[]
  this.plaques=S.gov?.plaques||[]
  this.routes=S.city.routes||[]
  this.place=new Map()
  this.page='map'
  this.model.signature=JSON.stringify([S.club,S.city.routes,S.city.joint,S.gov])
  const moscow=new Date(Date.now()+10800000)
  const winter=[0,1,11].includes(moscow.getUTCMonth())
  this.weather=this.model.weather??(winter?'snow':'clear')
  this.snow=this.weather==='snow'
  for(const node of this.scene.children)node.shadow?.dispose()
  this.scene.clear()
  this.sunset(this.model.night??(moscow.getUTCHours()<7||moscow.getUTCHours()>=19),this.weather==='fog')
  const firms=S.catalog.flatMap(c=>{
   const live=S.club.filter(f=>f.kind===c.kind)
   return live.length?live:[{...c,level:0}]
  })
  const slots=this.zones.map(()=>[])
  for(const f of firms)slots[f.plan?.zone??f.zone??0].push({f,key:keyOf(f),label:name(f)})
  for(const h of this.towers)slots[8].push({h,key:'h'+h.id,label:h.badge+' '+h.name})
  // Keep the latest version of each recurring city project on its plot, with all earlier plaques in history.
  const seen=new Set()
  for(const p of this.plaques){
   if(seen.has(p.title))continue
   seen.add(p.title);slots[7].push({p,key:'p'+p.id,label:p.title})
  }
  for(const g of S.gov?.contracts||[])if(g.status==='open')slots[7].push({g,key:'g'+g.id,label:g.title})
  this.ground()
  this.centers=centers.slice()
  // Each nine-lot extension has its own block, without removing existing businesses.
  let extra=0
  slots.forEach((items,i)=>{
   items.sort((a,b)=>(a.f?.id??a.p?.id??Infinity)-(b.f?.id??b.p?.id??Infinity))
   for(let start=0;start<Math.max(1,items.length);start+=9){
    let cx,cz
    if(!start)[cx,cz]=centers[i]
    else{cx=[-26,0,34][extra%3];cz=52+26*Math.floor(extra++/3)}
    this.block(cx,cz,i)
    for(let k=0;k<9;k++){
     const n=[4,6,2,8,0,3,7,5,1][k],x=cx+(n%3-1)*7.65,z=cz+(Math.floor(n/3)-1)*7.65
     const o=items[start+k]
     if(o)this.plot(o,i,x,z)
     else if(i===6&&!k)this.arena(x,z,1)
     else if(i===8&&k===0)this.tower(x,z,3,'#83d8ff',2,'P28')
     else if((k+i)%4===1||i===7)this.park(x,z,k)
     else this.house(x,z,1.3+((k+4)*(i+1)%6)+(i===2?4:0),i,k)
    }
   }
  })
  this.traffic()
  this.rain()
  this.rot=.48;this.tilt=.64
  this.header()
  this.act(this.model.selection||'map',true)
  this.run()
 }
 header(){
  const controls=this.host.querySelector('.p45tools')
  controls.innerHTML=b('sun',this.night?'День':'Ночь')+b('sky',({snow:'Снег',clear:'Ясно',rain:'Дождь',fog:'Туман'})[this.weather])
 }
 ground(){
  const asphalt=this.night?0x182b40:0x566273
  this.box(0,-.8,24,290,1.15,360,this.night?0x142942:this.snow?0x9aaec3:0x426760)
  this.box(17,-.1,14,9,.25,290,this.night?0x165278:0x3899b5)
  for(const x of [12.4,21.6])this.box(x,.02,16,.21,.56,135,0x8997a2)
  for(let i=0;i<130;i++){
   const x=13+(i*13%81)*.096,z=(i*17%123)-56
   this.box(x,.05,z,.12+(i%4)*.1,.035,.075,i%3?0x398aaa:0xcfaa74)
  }
  for(const z of [-39,-13,13,39]){
   this.box(2,.25,z,85,.48,2.7,asphalt)
   for(let n=-39;n<=46;n+=2)this.box(n,.502,z,1,.022,.048,white)
   for(const side of [-1,1]){
    this.box(17,.67,z+side*1.35,12,.18,.09,gold)
    for(const x of [13,21]){
     this.box(x,2.15,z+side*1.32,.19,4.7,.23,white)
     for(const span of [-2,-1,1,2])this.beam([x,4.4,z+side*1.32],[x+span*1.55,.65,z+side*1.32],.042,white)
    }
   }
  }
  for(const x of [-39,-13,47])this.box(x,.23,0,2.5,.48,80,asphalt)
  for(let i=0;i<62;i++){
   const r=76+(i*31%13),x=Math.sin(i*TAU/62)*r,z=Math.cos(i*TAU/62)*r
   if(z>38||Math.abs(x-17)<7)continue
   const h=5+((i*17)%18)
   this.box(x,h*.5,z,4,h,4,0x365574)
   this.box(x,h+.23,z,3.54,.35,3.54,0x719aba)
   if(this.q&&i%3===0)for(let k=1;k<h;k+=1.1)for(let j=-1;j<2;j++){
    this.box(x+j,k,z+2.01,.54,.5,.05,(Math.round(k)+j+i)%3===1?gold:0x7cc1de)
    this.box(x+2.01,k,z+j,.05,.5,.54,(Math.round(k)+j+i)%4===2?gold:0x6399b3)
   }
   for(let k=2;k<h;k+=2)this.box(x,k,z,4.05,.11,4.05,k%3?0x8cabc1:gold)
  }
 }
 block(x,z,i){
  this.box(x,0,z,23.5,.65,23.5,this.night?0x273b4e:0x717e88)
  for(const dir of [-1,1]){
   this.box(x,.34,z+dir*3.82,23.4,.02,.055,0xadbac3)
   this.box(x+dir*3.82,.34,z,.055,.02,23.4,0xadbac3)
   for(let n=-10;n<12;n+=4){
    this.box(x+n,1,z+dir*11.52,.07,1.2,.07,0x75889a)
    this.box(x+n,1.65,z+dir*11.52,.3,.11,.21,gold)
   }
  }
  this.sign(this.zones[i],x,1.05,z+11.46,4.35,.86,accents[i])
 }
 tree(x,z,h=1.7){
  this.cyl(x,.75,z,.14,.8,.14,0x6a4830)
  for(let n=0;n<3;n++)this.shape('fir',x,.92+h*(.2+.22*n),z,h*(.78-n*.12),h*.68,h*(.78-n*.12),this.snow&&n===2?white:0x1e6a5a)
 }
 park(x,z,k){
  this.box(x,.47,z,6.45,.29,6.45,this.snow?0xb7d2de:0x459066)
  for(let j=0;j<4;j++)this.tree(x+(j%2?2:-2),z+(j>1?2:-2),1.25+(k+j)%4*.3)
  this.cyl(x,.76,z,2.6,.33,2.6,white);this.cyl(x,.98,z,2.26,.15,2.26,0x3a97b7)
  this.cyl(x,1.15,z,.34,.54,.34,white)
 }
 house(x,z,h,i,k){
  this.box(x,.5,z,6.55,.32,6.55,this.snow?0xadc2cf:0x82948b)
  this.box(x,.63+h/2,z,4,h,3.8,[0x65819a,0x8a8684,0x456383,0xb6b0a3][k%4])
  for(let j=1;j<h;j+=1.05){
   this.box(x,.72+j,z,4.04,.5,3.85,0x163850)
   for(let s=0;s<4;s++)if((s+Math.round(j)+k)%3!==1){
    this.box(x-1.42+s*.94,.75+j,z+1.94,.57,.34,.04,this.night?gold:0x92bece)
    this.box(x+2.03,.75+j,z-1.35+s*.89,.04,.32,.5,this.night?gold:0x92bece)
   }
  }
  this.box(x,h+.7,z,4.16,.22,4,this.snow?white:0x698098)
  this.box(x-.5,h+1,z,1.4,.5,1,0x495767)
  this.tree(x-2.65,z+2,1.2)
 }
 tower(x,z,l,c,style,label){
  const h=3.6+l*2.35
  for(const s of [-1,1]){
   const height=h*(s===1||style===2?1:.73)
   for(let j=0;j<height;j+=.91){
    const w=style===0?2.54-Math.floor(j/3)*.21:2.22
    this.box(x+s*1.32,j+1.15,z,w,.92,3.65,0x193b60)
    this.box(x+s*1.32,j+1.53,z,w+.07,.11,3.72,j+1>=height?'!'+c:0x7dacc8)
    for(let t=0;t<3;t++){
     const lit=(Math.floor(j*3)+t+(s+1))%5<2
     this.box(x+s*1.32+(t-1)*w*.29,j+1.11,z+1.84,w*.22,.47,.03,lit&&this.night?gold:0x4984a4)
     this.box(x+s*(1.34+w/2),j+1.11,z+1.1*(t-1),.05,.47,.8,lit&&this.night?gold:0x4c7294)
    }
   }
   this.box(x+s*2.42,height/2+.92,z-1.85,.1,height,.11,'!'+c)
   if(style===1)this.shape('fir',x+s*1.32,height+1.9,z,2,3,2,0x9dbed1)
  }
  this.box(x,h*.57,z,2,.8,1.55,0x9fb7cf)
  this.box(x,1.1,z+2.13,3.32,.93,.87,0x133758)
  for(const s of [-1,1]){
   this.box(x+s*.36,1.15,z+2.58,.58,.86,.04,0x5ba5b3)
   this.box(x+s*1.52,1.2,z+2.58,.09,.83,.08,gold)
  }
  this.box(x,1.72,z+2.04,3.66,.14,1.4,white)
  this.sign(label,x,h*.54,z+1.96,4.8,1,c)
  return h+2
 }
 arena(x,z,l){
  this.cyl(x,1,z,6.2,1.1,5,0x668aaa)
  this.cyl(x,1.62,z,6.22,.19,5.04,'!#c8faff')
  this.box(x,1.76,z,4.1,.14,2.7,0x2b955e)
  this.box(x,1.844,z,.06,.02,2.7,white)
  for(const a of [-1,1])for(const d of [-1,1]){
   this.box(x+a*2.2,1.55,z+d*1.7,.09,2+l*.2,.09,white)
   this.box(x+a*2.2,2.6+l*.1,z+d*1.7,.7,.33,.15,'!#ffffff')
  }
 }
 plot(o,i,x,z){
  const f=o.f,l=f?.level||1,kind=f?.kind||''
  const hq=o.h||this.towers.find(h=>h.ids.includes(f?.id))
  const own=this.state.mine.some(m=>m.id===f?.id)
  const accent=hq?colors[hq.color]:own?'#69ffcf':accents[i]
  let high=3.4
  const pad=this.snow?0xb3cad7:0x849794
  this.box(x,.5,z,6.58,.29,6.58,pad)
  this.box(x,.655,z,6.16,.08,6.16,this.night?0x354c63:0x788791)
  this.box(x-.28,.713,z-.29,5.47,.016,4.78,this.night?0x192a3b:0x435362)
  if(o.h)high=this.tower(x,z,hq.tier,accent,hq.style,o.label)
  else if(o.g||o.p)high=this.project(o,x,z)
  else if(kind==='fc')this.arena(x,z,l)
  else if(['hotel','office','build','mall'].includes(kind))high=this.tower(x,z,l,accent,['hotel','office','mall'].indexOf(kind)+1,o.label)
  else if(kind==='oil'||kind==='gas'||kind==='wash'||kind==='air'){
   if(kind==='air'){
    this.box(x,1.22,z-1.6,5.5,1.08,1.45,0x306492)
    this.box(x,1.88,z-1.6,5.6,.18,1.52,white)
    this.cyl(x+1.79,2.14,z-1.64,.52,3.08,.52,white)
    this.cyl(x+1.79,3.48,z-1.64,1,.65,1,0x3e9cb0)
    this.box(x,1,z+.85,3.46,.4,.46,white)
    this.box(x,1.06,z+.85,.81,.11,3.5,white)
    this.box(x-1.32,1.28,z+.85,.55,.44,.17,0xf6594a)
    high=4.5
   }else if(kind==='oil'){
    for(let n=-1;n<=1;n++){
     this.cyl(x+1.8*n,1.9,z,1.62,2.4+l*.22,1.62,white)
     this.cyl(x+1.8*n,2.62,z,1.64,.32,1.64,0xd66f45)
    }
    high=4.4
   }else{
    this.box(x,1.54,z-1.7,5.1,1.72,1.44,dark)
    for(const a of [-1,1]){
     this.box(x+a*1.69,1.7,z+.7,.15,2,.15,white)
     this.box(x+a*1.69,1.22,z+.8,.6,1,.55,0x34758c)
    }
    this.box(x,2.76,z+.76,5.7,.37,2.9,white)
    this.box(x,2.76,z+.76,5.74,.19,2.94,'!'+accent)
   }
  }else if(['factory','food','plant','depot','farm'].includes(kind)){
   this.box(x,1.65,z,5.2,2,3.5,0x845d49)
   for(const a of [-1,0,1]){
    this.box(x+a*1.7,2.72,z,1.75,.27,3.68,this.snow?white:0x617381,0,.26)
    this.box(x+a*1.55,1.4,z+1.78,1.15,1.38,.1,0x435775)
   }
   if(!['farm','depot'].includes(kind)){
    for(let k=0;k<2;k++){
     this.cyl(x+k*1.4,2.6,z-1.48,.65,3+l*.57,.65,0xaf5844)
     this.cyl(x+k*1.4,3.64+l*.28,z-1.48,.67,.4,.67,white)
    }
    high=5+l*.33
   }
  }else{
   const width=3+l*.41,floors=1+Math.floor(l/2)
   high=1+floors*1.54
   for(let a=0;a<floors;a++){
    const y=1.44+a*1.54
    this.box(x,y,z-.3,width,1.5,3.2,['club','slots','book'].includes(kind)?0x453566:0x9e6750)
    this.box(x,y,z-.3,width+.04,.93,3.25,this.night?'!#ffb666':0x5d97ab)
    for(let j=-2;j<=2;j++)this.box(x+j*width*.237,y,z+1.37,.11,1.36,.1,dark)
    this.box(x,y+.76,z-.3,width+.25,.19,3.48,this.snow?white:dark)
   }
   for(let n=-3;n<=3;n++)this.box(x+n*.46,2.03,z+1.76,.46,.13,1,n%2?'!'+accent:white,0,0,.25)
   for(let a=0;a<Math.min(3,l);a++)this.cyl(x-1.74+a*1.7,1.15,z+2.47,.73,.11,.73,white)
   this.tree(x-2.7,z+1.68,1.18)
  }
  if(f){
   this.sign(o.label,x,1.18,z+2.97,4.1,.78,accent)
   for(let k=0;k<(f.level||0);k++)this.box(x+2.5,.77,z+1.68-k*.42,.55,.13,.22,'!'+accent)
  }
  if(own||hq||o.p)for(const d of [-1,1]){
   this.box(x,.68,z+3.23*d,6.5,.08,.08,'!'+accent)
   this.box(x+3.23*d,.68,z,.08,.08,6.5,'!'+accent)
  }
  Object.assign(o,{x,z,i,high,own})
  this.place.set(o.key,o)
  this.target(o.key,x,high/2+.4,z,6.36,high,6.36)
 }
 project(o,x,z){
  const n=o.p?.parts||0,label=o.label
  const h=.72+n*.64
  if(n<5){
   this.box(x,.83,z,5.35,.23,4.38,0xc3b593)
   for(let a=0;a<n;a++)this.box(x,1+a*.62,z,4.7,.18,4,white)
   for(const a of [-1,1])for(const k of [-1,1])this.box(x+a*2,h/2+.65,z+1.7*k,.16,h,.16,n===4?gold:dark)
   this.box(x-2.68,3,z,.29,5,.31,0xff9832)
   this.box(x-.89,5.35,z,5.88,.18,.21,0xffb637)
   this.box(x+1.81,4.7,z,.055,1.3,.055,dark)
  }else if(/стадион|матч|дерби|кубка|чемпионат/i.test(label))this.arena(x,z,3)
  else if(/ёлка|рождеств/i.test(label)){
   this.tree(x,z,4.2)
   for(let j=0;j<20;j++)this.shape('ball',x+Math.cos(j)*(1.55-j*.065),1.66+j*.18,z+Math.sin(j)*(1.55-j*.065),.26,.26,.26,j%2?gold:'!#ff504b')
  }else if(/трасс|дорог|узел|ралли|марафон|автопробег/i.test(label)){
   this.box(x,.89,z,6,.22,3,dark)
   for(let j=-2;j<=2;j++){
    this.box(x+j,1.02,z,.55,.03,.075,white)
    for(const k of [-1,1])this.box(x+j,1.2,z+k*1.54,.18,.28,.18,gold)
   }
   this.box(x,2.8,z,1.14,.47,3.37,0x25a287)
   for(const k of [-1,1])this.box(x,1.7,z+1.65*k,.22,2.24,.22,white)
  }else if(/квартал|ТЦ|форум|школ/i.test(label))this.house(x,z,4.3,1,2)
  else{
   for(let j=-1;j<2;j++){
    this.box(x+j*1.8,1.51,z,1.64,1.64,2,0x576987)
    this.shape('fir',x+j*1.8,2.99,z,2.48,1.58,2.48,j===0?gold:0xc86147)
   }
  }
  this.sign(label,x,1.18,z+2.76,4.73,.85)
  return 5.55
 }

 traffic(){
  const cars=new T.InstancedMesh(this.geom('box'),new T.MeshLambertMaterial(),192)
  const part=new T.Object3D()
  let idx=0
  const items=[]
  const vehicle=(x,y,z,dx,dz,time,len,color,scale=1)=>{
   const a=Math.atan2(-dz,dx),id=idx;idx+=3
   ;[color,0x446178,0xffdb94].forEach((c,j)=>cars.setColorAt(id+j,new T.Color(c)))
   items.push(t=>{
    const f=(t*3.2/len+time)%1
    for(let j=0;j<3;j++){
     const off=j===2?.55*scale:0
     part.position.set(x+f*dx+off*dx/len,y+(j===1?.27:.1)*scale,z+f*dz+off*dz/len)
     part.rotation.y=a;part.scale.set([1.13,.63,.08][j]*scale,[.29,.21,.17][j]*scale,.51*scale)
     part.updateMatrix();cars.setMatrixAt(id+j,part.matrix)
    }
   })
  }
  for(const z of [-39,-13,13,39])for(const side of [-1,1])for(let n=0;n<5;n++)
   vehicle(43*side,.61,z+side*.61,-84*side,0,n*.197+Math.abs(z)*.013,84,[0xebb446,0xe5edf9,0xc16450,0x4288e4,0x627994][n])
  for(const x of [-39,-13,47])for(let n=0;n<4;n++)vehicle(x+.6,.57,-39,0,78,n*.22,78,white)
  for(const d of [-1,1])vehicle(17+d*1.68,.22,-39*d,0,78*d,d>0?.23:.65,78,0xf6d8a4,1.68)
  this.box(-41,.21,0,.98,.12,85,dark)
  for(let n=0;n<4;n++)vehicle(-41,.64,-41,0,82,.31+n*.021,82,0xfa9442,1.47)
  cars.count=idx;cars.frustumCulled=false;this.scene.add(cars)
  const plane=new T.Group()
  for(const [x,y,z,w,h,d] of [[0,0,0,4,.34,.45],[0,.02,0,1,.12,4.52],[-1.66,.35,0,.58,.67,.17],[-1.6,0,0,.68,.14,1.95]]){
   const item=this.moving('box',w,h,d,x?0x48b4e8:white)
   item.position.set(x,y,z);plane.add(item)
  }
  this.scene.add(plane)
  const people=new T.InstancedMesh(this.geom('cyl'),new T.MeshLambertMaterial(),72)
  people.frustumCulled=false;this.scene.add(people)
  for(let i=0;i<72;i++)people.setColorAt(i,new T.Color([0xff8962,0xffd283,0x5391cb,0x55dfc8][i%4]))
  this.ticks.push(t=>{
   for(const fn of items)fn(t)
   cars.instanceMatrix.needsUpdate=true
   for(let i=0;i<72;i++){
    const [x,z]=centers[i%9]
    part.rotation.y=0;part.scale.set(.16,.44,.16)
    part.position.set(x+10.9*Math.sin(i+t*.1),.59,z+(i%2?10.94:-10.94))
    part.updateMatrix();people.setMatrixAt(i,part.matrix)
   }
   people.instanceMatrix.needsUpdate=true
   const f=t*5%150
   plane.position.set(f-75,Math.min(18,3+f*.23),-14+f*.12)
  })
  const paths=new Map()
  for(const route of this.routes){
   const src=this.place.get('f'+route.src),dst=this.place.get('f'+route.dst)
   if(!src||!dst)continue
   const a=src.z+3.82,d=dst.z+3.82
   const [cx,cz]=centers[src.i],[tx,tz]=centers[dst.i]
   const from=src.x+(src.x<cx?-3.82:3.82),to=dst.x+(dst.x<tx?-3.82:3.82)
   const row=cz+(tz<cz?-13:13)
   const points=[[src.x,a],[from,a],[from,row],[to,row],[to,d],[dst.x,d]]
   const path=new T.CurvePath()
   for(let j=1;j<points.length;j++){
    const [x,z]=points[j-1],[u,v]=points[j]
    if(x===u&&z===v)continue
    this.box((x+u)/2,.77,(z+v)/2,Math.abs(x-u)+.12,.065,Math.abs(z-v)+.12,'!#52ffce')
    path.add(new T.LineCurve3(new T.Vector3(x,1.03,z),new T.Vector3(u,1.03,v)))
   }
   if(!path.curves.length)continue
   const truck=this.moving('box',1.33,.58,.57,0xffca65)
   const length=path.getLength()
   paths.set(route.dst,{path,truck,length})
  }
  this.ticks.push(t=>{for(const {path,truck,length} of paths.values()){
   const f=(t*3/length+.21)%1,d=path.getTangent(f)
   truck.position.copy(path.getPoint(f));truck.rotation.y=Math.atan2(-d.z,d.x)
  }})
 }
 rain(){
  if(!['snow','rain'].includes(this.weather))return
  const flakes=new Float32Array((this.q+1)*320*3)
  for(let j=0;j<flakes.length;j+=3){flakes[j]=Math.random()*84-42;flakes[j+1]=Math.random()*38;flakes[j+2]=Math.random()*84-42}
  const geom=new T.BufferGeometry();geom.setAttribute('position',new T.BufferAttribute(flakes,3))
  const cloud=new T.Points(geom,new T.PointsMaterial({color:white,size:this.snow?.105:.085,transparent:true,opacity:.83}))
  this.scene.add(cloud)
  this.ticks.push((t,dt)=>{
   cloud.position.set(this.focus.x+Math.sin(t)*.5,0,this.focus.z)
   for(let j=1;j<flakes.length;j+=3)flakes[j]=(flakes[j]+38-dt*(this.snow?1.18:18))%38
   geom.attributes.position.needsUpdate=true
  })
 }
 act(key,snap=false){
  const S=this.state, data=[...this.place.values()],o=this.place.get(key)
  const goto=(op,...args)=>this.host.leave(()=>this.model.go(op,...args))
  if(key==='sun'||key==='sky'){
   if(key==='sun')this.model.night=!this.night
   else this.model.weather=({snow:'clear',clear:'rain',rain:'fog',fog:'snow'})[this.weather]
   return this.host.rebuild()
  }
  if(key==='open'&&this.selected){
   const {f,h,g,p}=this.selected
   if(f)return goto('firm',f.kind,f.id||0)
   if(h)return goto('hq',h.id)
   if(g||p)return goto('gov',g?.id||p.id)
  }
  if(key.startsWith('go:'))return goto(key.slice(3))
  if(key==='design')return goto('style',this.selected.h.id)
  if(key==='council')return goto('board',this.selected.h.id)
  if(key==='reload')return goto('reload')
  if(key==='back')return this.act('map')
  this.model.selection=key
  this.selected=o
  const rail=[['map','Город'],['own','Мои'],['tower','Холдинги'],['works','Заказы'],['routes','Поставки'],...S.city.zones.map((x,i)=>['z'+i,x])]
  this.rail.innerHTML=rail.map(([id,n])=>b(id,n,id===key)).join('')
  this.rail.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest',inline:'nearest'})
  const list=a=>a.map(v=>b(v.key,v.label+(v.f?.id?' №'+v.f.id:''))).join('')
  let links='',title='',info='',pins=[],target=[4,2,1,111],foot=''
  if(this.link){
   this.scene.remove(this.link);this.link.geometry.dispose();this.link.material.dispose();this.link=null
  }
  this.tilt=.74
  if(o){
   const {f,h,g,p,x,z,high,own}=o
   title=o.label
   this.tilt=.78;this.rot=.38
   target=[x,high*.46,z,Math.max(13,high*1.93)]
   pins=[o]
   if(f){
    const tower=this.towers.find(t=>t.ids.includes(f.id))
    const m=S.mine.find(v=>v.id===f.id)
    info=f.id?`${this.zones[o.i]} · №${f.id} · ур. ${f.level}${m?' · ваша доля '+fmt(m.mine)+'%':''}`:`${this.zones[o.i]} · доступно в каталоге · ${fmt(f.price)} ₽`
    links=b('open',own?'Управлять':f.id?'Владельцы':'К покупке',true)+(tower?b('h'+tower.id,tower.name):'')+b('z'+o.i,'Район')
   }else if(h){
    const mine=S.city.joint.groups.find(a=>a.id===h.id),pending=S.city.joint.decisions.filter(a=>a.h===h.id&&!a.agreed)
    info=`Штаб-квартира · ур. ${h.tier}/5 · ${S.city.joint.styles[h.style]}${mine?' · резерв '+fmt(mine.balance)+' ₽':''}`
    links=(mine?b('council','Совет'+(pending.length?' · '+pending.length:''),true)+b('open','Кабинет')+b('design','Облик'):'')+list(h.ids.map(id=>this.place.get('f'+id)).filter(Boolean))
    pins.push(...h.ids.map(id=>this.place.get('f'+id)).filter(Boolean))
   }else if(g){
    const bid=g.mine?.[0]
    const positions=(bid?.ready||[]).map(id=>this.place.get('f'+id)).filter(Boolean)
    if(positions.length>1){
     const x=positions.reduce((n,r)=>n+r.x,0)/positions.length
     const z=positions.reduce((n,r)=>n+r.z,0)/positions.length
     target=[x,1,z,Math.max(32,...positions.map(r=>Math.hypot(r.x-x,r.z-z)*4.1))]
     this.tilt=1.15;pins=positions
     const points=positions.map(q=>new T.Vector3(q.x,q.high+.7,q.z))
     const arc=new T.CatmullRomCurve3(points)
     this.link=new T.Mesh(new T.TubeGeometry(arc,40,.115,5,false),new T.MeshBasicMaterial({color:0x79ffce}))
     this.scene.add(this.link)
    }
    info=bid?g.roles.map((r,j)=>r.name+' '+(bid.ready?.[j]?'✓':bid.roles[j]?'· ждём':'· пусто')).join(' / '):g.roles.map(r=>r.name).join(' · ')
    foot=`Бюджет ${fmt(g.budget)} ₽ · заявки до ${new Date(g.deadline*1000).toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})} МСК`
    links=b('open','К заявке',true)+list(data.filter(v=>v.f?.id&&g.roles.some(r=>r.kinds.some(k=>k.kind===v.f.kind))))
   }else if(p){
    info=`${p.winner} · ${p.completed||p.start||''} · ${p.parts}/5`
    foot=p.parts===0?'Подготовка площадки':types[p.parts-1]
    links=b('works','История')+(S.gov.contracts.some(c=>c.id===p.id)?b('open','Выплаты',true):'')
   }
  }else if(key.startsWith('z')||key==='tower'||key==='works'){
   const i=key==='tower'?8:key==='works'?7:Number(key.slice(1))
   let [x,z]=centers[i]
   title=this.zones[i];target=[x,2,z,44]
   pins=data.filter(v=>v.i===i);links=list(pins)
   if(i===7){
    const older=this.plaques.filter(p=>!this.place.has('p'+p.id))
    links=b('go:gov','Госзаказы',true)+links
    if(older.length)foot=older.map(p=>[p.title,p.winner,p.completed].join(' · ')).join('\n')
    info=pins.length?'Выберите проект':'Пока нет проектов'
   }else if(i===8){
    links=b('go:hq','Управление',true)+links;info='Уровень башни зависит от стоимости компаний'
   }else info='Выберите здание на карте или в списке'
  }else if(key==='routes'||key.startsWith('r:')){
   const r=this.routes.find(r=>'r:'+r.dst===key)||this.routes[0]
   title='Поставки'
   if(r){
    const a=this.place.get('f'+r.src),d=this.place.get('f'+r.dst)
    pins=[a,d]
    target=[(a.x+d.x)/2,1,(a.z+d.z)/2,Math.max(30,Math.hypot(a.x-d.x,a.z-d.z)*1.97)]
    this.tilt=1.09
    info=`${a.label} → ${d.label} · до ${r.until}`
    links=list(pins)+this.routes.map(tr=>b('r:'+tr.dst,'№'+tr.src+' → №'+tr.dst,tr===r)).join('')
   }else{info='Нет действующих договоров. Выберите компанию, чтобы настроить поставки.';links=b('own','Мои компании',true)}
  }else if(key==='own'){
   pins=data.filter(v=>v.own);title='Мои предприятия';links=list(pins)+b('go:own','Управление',true)
   info=pins.length?'Выберите предприятие':'Откройте первое предприятие'
  }else{
   this.model.selection='map';title='Город клуба';this.rot=.79;this.tilt=.36;target=[6,4,0,66]
   info=`Предприятия ${S.club.length} · Холдинги ${this.towers.length} · Поставки ${this.routes.length}`
   const urgent=data.find(v=>v.g)||data.find(v=>v.p&&!v.p.completed)
   links=(urgent?b(urgent.key,urgent.label,true):b('works','Госзаказы',true))+b('go:sport','Стадион')+b('go:stocks','Биржа')+b('go:games','Столы')+b('reload','Обновить')
   this.labels(centers.map(([x,z],i)=>[this.zones[i],i===7?'works':i===8?'tower':'z'+i,x,7,z]))
  }
  if(this.model.selection!=='map')this.labels(pins.map(v=>[v.label,v.key,v.x,v.high+1.55,v.z]))
  this.jump(...target,snap)
  this.caption.textContent=title
  this.panel.innerHTML=`<div>${esc(info)}</div>${foot?'<small>'+esc(foot)+'</small>':''}<div class="p45row">${links}</div>`
  this.panel.scrollTop=0
 }
}
