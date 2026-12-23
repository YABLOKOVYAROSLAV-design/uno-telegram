// City and company controls, loaded inline by game_page.
const hash36=location.hash
let space36=location.search.includes('shares')?'equity':'city',zone36=-1,mapFold35=false,zoom22=1
const hour36=new Date(Date.now()+10800000).getUTCHours()
let night22=hour36<7||hour36>=19, mapZone36=-1
function nav36(){
 const tabs=[['city','Город','tables'],['own','Мои','service'],['shop','Купить','economy'],['equity','Доли','rank'],['group','Холдинг','players'],...(S.gov?[['gov','Госзаказ','slip']]:[])]
 return `<nav id="bizNav"${tabs.length>5?' style="grid-template-columns:repeat('+tabs.length+',minmax(0,1fr))"':''}>`+tabs.map(([key,title,icon])=>
 `<button data-go="${key}" onclick="page36('${key}')">${window.navIcon34?.(icon)||''}${title}${key==='own'&&S.offers.some(x=>!x.out)||key==='group'&&S.city?.joint?.decisions.some(x=>!x.agreed)||key==='gov'&&govDot39()?' •':''}</button>`).join('')+'</nav>'
}
function page36(key,scroll=true){
 space36=key
 for(const el of document.querySelectorAll('[data-space]'))el.hidden=!!S.city&&el.dataset.space!==key
 for(const el of document.querySelectorAll('[data-go]'))el.setAttribute('aria-pressed',el.dataset.go===key)
 document.body.dataset.space36=key
 if(scroll)window.scrollTo(0,0)
}
function jump22(id){
 if(id.startsWith('shop22')){shopMode35='all';zone36=-1;$('catalog35').innerHTML=catalog35();page36('shop')}
 else page36(id==='board22'?'equity':'own')
 $(id)?.scrollIntoView({block:'start'})
}
function zoneSelect36(){
 if(!S.city)return ''
 return `<select aria-label="Район" onchange="zone36=+this.value;$('catalog35').innerHTML=catalog35()"><option value="-1">Все районы</option>${S.city.zones.map((v,i)=>`<option value="${i}" ${zone36===i?'selected':''}>${esc(v)}</option>`).join('')}</select>`
}
function scale22(v){
 zoom22=Math.min(1.7,Math.max(.7,zoom22+v))
 const el=$('town22'),x=(el.scrollLeft+el.clientWidth/2)/$('model36').offsetWidth,y=(el.scrollTop+el.clientHeight/2)/$('model36').offsetHeight
 $('model36').style.width=worldWidth36*zoom22+'px'
 el.scrollTo(x*$('model36').offsetWidth-el.clientWidth/2,y*$('model36').offsetHeight-el.clientHeight/2)
}
let worldWidth36=0
function city22(){
 const lots=S.catalog.flatMap((c,j)=>{
  const owned=S.club.filter(b=>b.kind===c.kind)
  return (owned.length?owned:[null]).map(b=>({c,b,j,mine:S.mine.find(v=>v.id===b?.id)}))
 }).filter(x=>mapZone36<0||(x.b?.plan?.zone??x.c.zone)===mapZone36)
 lots.sort((a,b)=>Number(!!b.mine)-Number(!!a.mine)||Number(!!b.b)-Number(!!a.b))
 return `<section class="district22"><div class="row"><b>Мой город</b><div class="lens22">
 <button aria-label="Свернуть или раскрыть карту" onclick="mapFold35=!mapFold35;$('town22').hidden=mapFold35;this.textContent=mapFold35?'↓':'↑'">${mapFold35?'↓':'↑'}</button>
 <button aria-label="Уменьшить" onclick="scale22(-.15)">−</button><button aria-label="День или ночь" onclick="night22=!night22;$('town22').classList.toggle('night22');this.textContent=night22?'☀':'☾'">${night22?'☀':'☾'}</button><button aria-label="Увеличить" onclick="scale22(.15)">+</button></div></div>
 <div id="town22" ${mapFold35?'hidden':''} class="${night22?'night22':''}">${model36(lots)}</div>
 <div class="rail36">${['Все районы',...(S.city?.zones||[])].map((v,i)=>`<button aria-pressed="${mapZone36===i-1}" onclick="filterCity36(${i-1})">${esc(v)}</button>`).join('')}</div></section>`
}
function filterCity36(zone){
 mapZone36=zone
 document.querySelector('.district22').outerHTML=city22()
 mount36()
 document.querySelector('.district22 [aria-pressed=true]')?.scrollIntoView({block:'nearest',inline:'center'})
}
// Orthographic projection. Each lot uses a real height, two lit facades and a rooftop.
function model36(lots){
 const cols=Math.max(2,Math.min(4,Math.ceil(Math.sqrt(lots.length/2)))),rows=Math.ceil(lots.length/cols)
 const w=worldWidth36=cols*170+96,h=Math.max(320,rows*104+104)
 let roads='',blocks='',labels=''
 const poly=(points,fill,attr='')=>`<polygon points="${points.map(v=>v.join(',')).join(' ')}" fill="${fill}" ${attr}/>`
 const outline=(x,y,s)=>[[x-s,y],[x,y-s*.57],[x+s,y],[x,y+s*.57]]
 function box(x,y,r,z,palette){
  const base=outline(x,y,r),roof=outline(x,y-z,r)
  return poly([base[0],base[3],roof[3],roof[0]],palette[0])+poly([base[3],base[2],roof[2],roof[3]],palette[1])+poly(roof,palette[2])
 }
 const tint=[['#d47746','#984654','#ffe2ad'],['#6389b2','#285079','#b2e2f1'],['#6a75b2','#394571','#d4e4ff'],['#617482','#35495e','#b6c8d3'],['#c36e9f','#773d67','#ffd4d2'],['#e1ae61','#a36852','#fff1c8'],['#34aa96','#196f71','#b4fae5']]
 for(let y=-h;y<h*2;y+=194){
  for(const s of [-1,1]){
   const path=`M-50 ${y+50}l${w+100} ${s*(w+100)*.57}`
   roads+=`<path d="${path}" stroke="var(--asphalt)" stroke-width="23"/><path d="${path}" stroke="#d3e2ec88" stroke-dasharray="7 7"/>`
   if(document.body.dataset.level!=='eco'&&!matchMedia('(prefers-reduced-motion: reduce)').matches)
    roads+=`<rect width="14" height="6" rx="2" fill="${s>0?'#ffb35a':'#d6f9ff'}"><animateMotion dur="${s>0?13:18}s" repeatCount="indefinite" begin="${-Math.abs(y%11)}s" rotate="auto" path="${path}"/></rect>`
  }
 }
 lots.forEach(({c,b,j,mine},i)=>{
  const row=Math.floor(i/cols),x=87+i%cols*170+(row%2)*85,y=106+row*104
  const p=tint[b?.plan?.zone??c.zone??j%7],r=36,high=24+(j*13%35)+(b?.level||0)*8
  let body=box(x,y,74,6,['#566976','#3b5055',mine?'#7fe3be':'var(--lot)'])
  body+=poly(outline(x+6,y-3,45),'#0c24384a')
  if(['bar','fc','slots'].includes(c.kind)){
   body+=box(x,y-6,43,22,p)+poly(outline(x,y-29,34),'#377a62')+poly(outline(x,y-29,27),'none','stroke="#ecfff4"')
   body+=`<ellipse cx="${x}" cy="${y-29}" rx="7" ry="4" fill="none" stroke="#fff"/>`
  }else{
   body+=box(x,y-6,r,high,p)
   for(let z=12;z<high;z+=10)for(let k=0;k<4;k++)for(let s of [-1,1]){
    let a=x+s*(4+8*k),v=y+11-4.56*k-z
    body+=poly([[a,v],[a+5*s,v-3],[a+5*s,v-8],[a,v-5]],(k+z+j)%3?'var(--glass)':'#305172')
   }
   if(j%3!==0)body+=box(x-5,y-high-8,15,7,p)
   else body+=`<path d="M${x} ${y-high-5}v-18" stroke="#fdf9cc" stroke-width="2"/><circle cx="${x}" cy="${y-high-23}" r="2" fill="#ff7c68"/>`
   if(j%2===0)body+=poly([[x-36,y-20],[x,y],[x-8,y+5],[x-44,y-15]],'#fbc166')
  }
  for(const s of [-1,1]){
   body+=`<path d="M${x+s*53} ${y-4}v-15" stroke="#735040" stroke-width="4"/><ellipse cx="${x+s*53}" cy="${y-24}" rx="9" ry="14" fill="var(--tree)"/><circle cx="${x+s*53-3}" cy="${y-28}" r="5" fill="#94df9b77"/>`
  }
  const action=`building22('${c.kind}',${b?.id||0})`
  blocks+=`<g onclick="${action}" class="lot36">${body}<g class="walker36"><path d="M${x+36} ${y+12}v-7" stroke="#fe9672" stroke-width="4"/><circle cx="${x+36}" cy="${y+3}" r="2.5" fill="#ffe5c7"/></g></g>`
  labels+=`<button class="pin36 ${mine?'mine36':''}" style="left:${100*x/w}%;top:${100*(y+17)/h}%" onclick="${action}"><b>${esc(b?.plan?.brand||c.name)}</b><small>${mine?rub(mine.kassa):b?esc(b.owners[0]?.name||'Клуб'):rub(c.price)}</small></button>`
 })
 return `<div id="model36" style="width:${w*zoom22}px;aspect-ratio:${w}/${h}"><svg viewBox="0 0 ${w} ${h}" width="100%" aria-hidden="true">${roads}${blocks}</svg>${labels}</div>`
}
function mount36(){
 const svg=$('model36')?.querySelector('svg')
 if(!svg||!window.IntersectionObserver)return
 const sync=()=>document.hidden||space36!=='city'||mapFold35||!svg.isConnected?svg.pauseAnimations?.():svg.unpauseAnimations?.()
 const observer=new IntersectionObserver(([e])=>e.isIntersecting?sync():svg.pauseAnimations?.())
 mount36.cleanup?.()
 observer.observe(svg)
 document.addEventListener('visibilitychange',sync)
 mount36.cleanup=()=>{observer.disconnect();document.removeEventListener('visibilitychange',sync)}
}
function news36(){
 if(!S.city)return ''
 const [today,...next]=S.city.news
 const item=n=>`<div class="newsRow"><span><small>${n.day.slice(5).split('-').reverse().join('.')} · расчёт в 00:00 МСК</small><b>${esc(n.label)}</b><small>${n.kinds.map(k=>esc(name(k))).join(', ')}</small></span><strong class="${cls(n.change)}">${n.change>0?'+':''}${n.change}</strong></div>`
 return `<div class="card news36"><span class="kicker36">ВЕДОМОСТИ КЛУБА</span>${item(today)}
 <details><summary>Прогноз спроса на два дня</summary>${next.map(item).join('')}<small>Изменения в пунктах спроса. Для старых предприятий действуют после настройки.</small></details></div>${auction36()}`
}
function auction36(){
 const a=S.city.auction,open=a.end>S.now,n=Math.max(10000,a.price+1000)
 return `<section class="card auction36"><span class="kicker36">АУКЦИОН НЕДЕЛИ</span><h2>${esc(a.title)}</h2>
 <p>Победитель управляет объектом 7 дней. Спрос в его предприятиях с ежедневной выручкой вырастет на 8 пунктов.</p>
 <div class="row"><span>${esc(a.leader||'Нет заявок')}</span><b>${rub(a.price)}</b></div>
 <small>${open?'До '+dt(a.end)+' МСК · шаг 1 000 ₽':'Торги завершены'}</small>
 ${open&&!a.mine?`<button class="go main" onclick="bid36()">Предложить от ${rub(n)}</button>`:a.mine?'<p>Ваше предложение лидирует</p>':''}</section>`
}
function bid36(){
 const a=S.city.auction
 sheet(`<h2>${esc(a.title)}</h2><p>Деньги резервируются в кошельке. Если вашу цену перебьют, они вернутся автоматически. После победы сумма уходит в фонд клуба.</p><input type="number" inputmode="numeric" id="bid36" value="${Math.max(10000,a.price+1000)}"><button class="go main" onclick="if(confirm('Зарезервировать '+rub(+$('bid36').value)+'?'))act({op:'bid',n:+$('bid36').value,week:${a.w}})">Участвовать</button>`)
}
const pct38=n=>n.toLocaleString('ru-RU',{maximumFractionDigits:2})+'%'
function available38(){
 const held=new Set((S.city?.joint?.decisions||[]).filter(p=>p.op==='joint').flatMap(p=>p.companies.map(b=>b.id)))
 return S.mine.filter(b=>b.mine>0&&!b.jointId&&!held.has(b.id))
}
function jointPanel38(){
 const j=S.city.joint
 if(!j)return ''
 const eligible=available38(),can=eligible.length>=2&&eligible.some(b=>b.owners.length>1)
 return `<section class="council38">
 <div class="row"><b>Совместные холдинги</b><button onclick="load()" aria-label="Обновить решения"><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M20 5v6h-6M20 11a8 8 0 1 0-1 6"/></svg></button></div>
 ${j.decisions.map(decision38).join('')}
 ${j.groups.map(holding38).join('')}
 ${can?`<article class="invite38"><span class="kicker36">ПАРТНЁРСТВО</span><h2>Объедините компании</h2>
 <p>Подойдёт любая доля. Прибыль останется у владельцев в прежних пропорциях.</p>
 <button class="main go" onclick="create38()">Создать совместный холдинг</button></article>`:!j.groups.length&&!j.decisions.some(p=>p.op==='joint')?`<div class="rights38">Для общего холдинга нужны доли хотя бы в двух компаниях. Минимум в одной должен быть совладелец. Проценты могут отличаться.</div>`:''}</section>`
}
function company38(b,control){
 const label=`<span class="mark38">${ART[b.kind]||'◆'}</span><span>${esc(b.name)}<small>№${b.id} · ${b.mine?'Ваша доля '+pct38(b.mine):'Компания партнёра'}</small></span>`
 return control&&b.mine?`<button class="firm38" onclick="manage36(${b.id})" aria-label="Управлять · ${esc(b.name)}">${label}<b>›</b></button>`:`<div class="firm38">${label}</div>`
}
function stakes38(companies){
 return `<details><summary>Доли по компаниям</summary>${companies.map(b=>{
  const owners=S.club.find(x=>x.id===b.id)?.owners||[]
  return `<p><b>${esc(b.name)} · №${b.id}</b><br>${owners.map(o=>esc(o.name)+' '+pct38(o.pct)).join(' · ')}</p>`
 }).join('')}</details>`
}
function create38(){
 const options=available38()
 sheet(`<span class="kicker36">СОВМЕСТНЫЙ ХОЛДИНГ</span><h2>Выберите компании</h2>
 <label>Название<input id="jointName38" maxlength="30" placeholder="Например, Север"></label>
 <div class="badges38">${['◆','▲','✦','◉','⬢'].map((k,i)=>`<button aria-label="Эмблема ${i+1}" aria-pressed="${!i}" onclick="badge38(this)">${k}</button>`).join('')}</div>
 <div id="pick38">${options.map(b=>`<button class="firm38" data-firm="${b.id}" aria-pressed="true" onclick="this.setAttribute('aria-pressed',this.getAttribute('aria-pressed')!=='true');selection38()"><span class="mark38">${ART[b.kind]||'◆'}</span><span>${esc(b.plan.brand||b.name)}<small>Ваша доля ${pct38(b.mine)} · №${b.id}</small></span><i></i></button>`).join('')}</div>
 <div class="rights38" id="partners38"></div><p>Все совладельцы должны подтвердить приглашение в разделе «Холдинг» в течение 72 часов. Доли и деньги останутся у владельцев.</p>
 <button id="submit38" class="main go" onclick="sendJoint38()">Пригласить партнёров</button>`)
 selection38()
}
function badge38(el){
 for(const b of document.querySelectorAll('.badges38 button'))b.setAttribute('aria-pressed',b===el)
}
function selection38(){
 const ids=Array.from(document.querySelectorAll('#pick38 [aria-pressed=true]'),b=>+b.dataset.firm)
 const names=new Map(ids.flatMap(i=>myBiz36(i).owners.filter(o=>o.id!==S.me).map(o=>[o.id,o.name])))
 $('submit38').disabled=ids.length<2||!names.size
 $('partners38').textContent=ids.length<2?'Выберите минимум две компании':names.size?'Приглашение получат · '+[...names.values()].join(', '):'Добавьте компанию с совладельцем'
 return ids
}
function sendJoint38(){
 const name=$('jointName38').value.trim()
 if(!name){$('jointName38').focus();$('jointName38').placeholder='Укажите название';return}
 const ids=selection38()
 const shares=Object.fromEntries(ids.map(i=>[i,Object.fromEntries(myBiz36(i).owners.map(o=>[o.id,Math.round(o.pct*100)]))]))
 act({op:'joint',ids,shares,badge:document.querySelector('.badges38 [aria-pressed=true]').textContent,name})
}
function decision38(p){
 const approvals=p.voters.filter(v=>v.yes).length
 const cost=p.voters.find(v=>v.me)?.cost
 return `<article class="invite38" data-proposal="${p.id}">
 <span class="kicker36">${p.agreed?'ЖДЁМ ПАРТНЁРОВ':'НУЖЕН ВАШ ОТВЕТ'} · ${approvals}/${p.voters.length}</span>
 <h2>${esc(p.title)}</h2><small>${esc(p.author)} · до ${dt(p.expires)} МСК</small>
 ${p.companies.map(b=>company38(b,false)).join('')}${p.op==='joint'?stakes38(p.companies):''}
 <div class="voters38">${p.voters.map(v=>`<span class="${v.yes?'up':''}">${v.yes?'✓':'○'} ${v.me?'Вы':esc(v.name)}${v.cost?' · '+rub(v.cost):''}</span>`).join('')}</div>
 ${cost?`<p>После согласия всех спишется ${rub(cost)} ${p.op==='jointSponsor'?'из вашего взноса':'из вашего кошелька'}.</p>`:''}
 <div class="acts">${p.agreed?'':`<button class="main" onclick="answer38(${p.id},true)">${p.op==='joint'?'Вступить':'Согласиться'}</button>`}
 <button onclick="answer38(${p.id},false)">${p.agreed?'Отменить предложение':'Отклонить'}</button></div></article>`
}
function answer38(proposal,yes){
 const p=S.city.joint.decisions.find(x=>x.id===proposal)
 if((yes&&p.op==='joint')||confirm(yes?'Подтвердить решение «'+p.title+'»?':'Закрыть предложение для всех участников?'))act({op:'resolve',proposal,yes})
}
function holding38(g){
 const total=g.companies.reduce((x,b)=>x+b.profit,0)
 const sponsorship=g.sponsor&&g.sponsor>=S.city.news[0].day
 const waiting=S.city.joint.decisions.some(p=>p.h===g.id)
 return `<article class="joint38" data-joint="${g.id}">
 <div class="brand38"><span>${esc(g.badge)}</span><div><small>КОМПАНИЙ · ${g.companies.length}　 ПАРТНЁРОВ · ${g.members.length}</small><h2>${esc(g.name)}</h2></div></div>
 <div class="acts"><button onclick="city45('h${g.id}')">Штаб-квартира 3D</button><button onclick="office45(${g.id},'hq')">Кабинет 3D</button><button onclick="look45(${g.id})">Облик башни</button></div>
 <section class="tally38"><div><small>Итог недели</small><b class="${cls(total)}">${sign(total)}</b></div><div><small>Общий резерв</small><b>${rub(g.balance)}</b></div></section>
 ${g.companies.map(b=>company38(b,true)).join('')}${stakes38(g.companies)}
 <details><summary>Партнёры · ваш взнос ${rub(g.own)}</summary>
 ${g.members.map(m=>`<div class="row"><span>${esc(m.name)}${m.me?' · вы':''}</span><b>${rub(m.amount)}</b></div>`).join('')}
 <p>Вывести можно только свой взнос. При смене состава собственников компания выйдет из холдинга. Если останется меньше двух компаний или партнёров, взносы вернутся автоматически.</p></details>
 <div class="acts"><button onclick="reserve38(${g.id},true)">Пополнить</button><button ${g.own?'':'disabled'} onclick="reserve38(${g.id},false)">Вывести</button></div>
 <details><summary>Совместные решения</summary>
 ${sponsorship?`<p>Спонсор Кубка до ${esc(g.sponsor)}</p>`:`<p>Спонсорство на 28 дней даст +6 к спросу. Расход делится пропорционально взносам. Изменение резерва отменит заявку.</p>
 <button class="go" ${g.balance<50000||waiting?'disabled':''} onclick="sponsor38(${g.id})">Спонсорство · 50 000 ₽</button>`}
 <button class="go" ${waiting||!available38().length?'disabled':''} onclick="addFirm38(${g.id})">Добавить компанию</button>
 <button class="go" ${waiting?'disabled':''} onclick="removeFirm38(${g.id})">Вывести компанию</button>
 <button class="go" ${waiting?'disabled':''} onclick="if(confirm('Предложить закрыть холдинг и вернуть взносы? Компании останутся у владельцев.'))act({op:'jointClose',h:${g.id}})">Предложить закрытие</button></details></article>`
}
function addFirm38(h){
 const g=S.city.joint.groups.find(x=>x.id===h)
 sheet(`<span class="kicker36">${esc(g.name)}</span><h2>Добавить компанию</h2>
 <p>Согласие нужно от всех партнёров холдинга и всех владельцев компании. Её совладельцы станут партнёрами холдинга. Доли и прибыль не меняются.</p>
 ${available38().map(b=>`<button class="firm38" onclick="act({op:'jointAdd',h:${h},id:${b.id}})"><span class="mark38">${ART[b.kind]||'◆'}</span><span>${esc(b.plan.brand||b.name)}<small>№${b.id} · ваша доля ${pct38(b.mine)}${b.owners.length>1?' · '+b.owners.filter(o=>o.id!==S.me).map(o=>esc(o.name)).join(', '):''}</small></span><b>+</b></button>`).join('')}`)
}
function removeFirm38(h){
 const g=S.city.joint.groups.find(x=>x.id===h)
 sheet(`<span class="kicker36">${esc(g.name)}</span><h2>Вывести компанию</h2>
 <p>Нужно согласие всех партнёров. Компания останется у владельцев. Если в холдинге останется меньше двух компаний или партнёров, он закроется, взносы вернутся.</p>
 ${g.companies.map(b=>`<button class="firm38" onclick="if(confirm('Предложить вывести эту компанию из холдинга?'))act({op:'jointRemove',h:${h},id:${b.id}})"><span class="mark38">${ART[b.kind]||'◆'}</span><span>${esc(b.name)}<small>№${b.id}</small></span><b>−</b></button>`).join('')}`)
}
function sponsor38(h){
 const g=S.city.joint.groups.find(x=>x.id===h)
 const maxCost=Math.ceil(50000*g.own/g.balance)
 if(confirm('Предложить спонсорство? Из вашего взноса после согласования спишется до '+rub(maxCost)+'.'))act({op:'jointSponsor',h,maxCost})
}
function reserve38(h,deposit){
 const g=S.city.joint.groups.find(x=>x.id===h),op=deposit?'jointIn':'jointOut',max=deposit?S.wallet:g.own
 sheet(`<span class="kicker36">${esc(g.name)}</span><h2>${deposit?'Внести в резерв':'Вернуть в кошелёк'}</h2>
 <p>${deposit?'В кошельке':'Ваш взнос'} · ${rub(max)}</p>
 <label>Сумма, ₽<input type="number" inputmode="numeric" id="cash38" min="1" max="${max}" required></label>
 <button class="main go" onclick="if($('cash38').reportValidity()&&confirm('Перевести '+rub(+$('cash38').value)+'?'))act({op:'${op}',h:${h},n:+$('cash38').value})">Перевести</button>`)
}
function group36(){
 if(!S.city)return ''
 const g=S.city.group,controlled=S.mine.filter(b=>b.major&&!b.jointId),a=S.city.auction
 const teamName=id=>esc(id?S.club.find(x=>x.id===id)?.plan?.brand||'Клуб №'+id:'Сборная города')
 const l=S.city.league
 return `${jointPanel38()}<section class="card" ${!g&&controlled.length<2?'hidden':''}><span class="kicker36">ЛИЧНЫЙ ХОЛДИНГ</span><h2>${g?esc(g.badge+' '+g.name):'Личный холдинг'}</h2>
 <p>Личный резерв доступен только вам. В списке компании, где вы основной владелец, вне совместных холдингов.</p>
 ${controlled.map(x=>`<div class="row"><span>${esc(x.plan.brand||x.name)}</span><b>${sign(x.week_in-x.week_cost)}</b></div>`).join('')}
 <p>Результат компаний за неделю · <b>${sign(controlled.reduce((n,x)=>n+x.week_in-x.week_cost,0))}</b></p>
 ${controlled.length>=2?`<button onclick="groupSheet36()">${g?'Название и эмблема':'Создать холдинг'}</button>`:'<small>Для создания нужны два предприятия под вашим управлением.</small>'}
 ${g?`<h3>Резерв · ${rub(g.balance)}</h3><div class="acts"><button onclick="reserve36('deposit')">Пополнить</button><button onclick="reserve36('withdraw')">Вывести</button></div>
 <p>Спонсор Кубка получает место в спортивном центре и +6 к спросу на 28 дней.</p>
 ${g.sponsor&&g.sponsor>=S.city.news[0].day?'<b>Договор до '+esc(g.sponsor)+'</b>':`<button onclick="if(confirm('Списать из резерва 50 000 ₽ за 28 дней?'))act({op:'sponsor'})">Стать спонсором · 50 000 ₽</button>`}`:''}
 ${a.mine&&a.end>S.now?'<p>На торгах зарезервировано '+rub(a.price)+'</p>':''}</section>
 <section class="card"><span class="kicker36">ФУТБОЛ · ЛИГА ГОРОДА</span><h2>Таблица за 28 дней</h2>
 ${l.ranking.map(([id,n],i)=>`<div class="row"><span>${i+1}. ${teamName(id)}</span><b>${n} оч.</b></div>`).join('')||'<p>Откройте футбольный клуб. В полночь команды сыграют первый тур.</p>'}
 ${l.games.map(([d,a,b,x,y])=>`<div class="row"><small>${esc(d.slice(5))} · ${teamName(a)} — ${teamName(b)}</small><b>${x}:${y}</b></div>`).join('')}
 <button class="go" onclick="location.replace('/sport'+hash36)">Перейти к прогнозам ↗</button></section>`
}
function groupSheet36(){
 const g=S.city.group
 sheet(`<h2>Ваш холдинг</h2><input placeholder="Название" id="brand36" maxlength="30" value="${esc(g?.name||'')}"><select id="badge36">${['◆','▲','✦','◉','⬢'].map(k=>`<option ${g?.badge===k?'selected':''}>${k}</option>`).join('')}</select><button class="go main" onclick="act({op:'group',name:$('brand36').value,badge:$('badge36').value})">Сохранить</button>`)
}
function reserve36(op){
 const verb=op==='deposit'?'В резерв':'В кошелёк'
 sheet(`<h2>${verb}</h2><small>Кошелёк ${rub(S.wallet)} · Резерв ${rub(S.city.group.balance)}</small><input type="number" inputmode="numeric" id="amount36" placeholder="Сумма, ₽"><button class="go main" onclick="if(confirm('${verb} · '+rub(+$('amount36').value)+'?'))act({op:'${op}',n:+$('amount36').value})">Перевести</button>`)
}
function businessControls36(b){
 return !b.plan?'':`${b.canManage??b.major?`<button class="main" onclick="manage36(${b.id})">Управлять</button>`:''}<button onclick="report36(${b.id})">Отчёт</button>${S.city?`<button onclick="company47(${b.id})">Макет 3D</button>`:''}${b.owners.length>1&&b.revenue?`<button onclick="vote36(${b.id})">Голосование</button>`:''}`
}
const myBiz36=id=>S.mine.find(x=>x.id===id)
function company47(id){
 const read=()=>{
  const b=myBiz36(id)
  if(!b?.plan||!S.city)return null
  return {name:b.plan.brand||b.name,level:b.level,mine:b.mine,net:b.week_in-b.week_cost,
   manage:b.canManage??b.major,chart:b.chart||[],zone:S.city.zones[b.plan.zone],
   branches:(b.branches||[]).map(i=>S.city.zones[i])}
 }
 p28Scene({mode:'world',kind:'company',read,go:op=>{
  const b=myBiz36(id)
  if(!b?.plan)return
  if(op==='district')return city45('z'+b.plan.zone)
  if(op==='manage'&&(b.canManage??b.major))return manage36(id)
  report36(id)
 }})
}
function report36(id){
 const b=myBiz36(id),p=b.plan
 sheet(`<span class="kicker36">ОТЧЁТ · №${id}</span><h2>${esc(p.brand||b.name)}</h2>
 <div class="row"><span>Выручка недели</span><b>${rub(b.week_in)}</b></div>
 <div class="row"><span>Расходы</span><b>${rub(b.week_cost)}</b></div>
 <div class="row"><span>Итог</span><b>${sign(b.week_in-b.week_cost)}</b></div>
 <p>Оценка компании ${rub(b.worth)} · 10 000 акций по ${rub(b.worth/10000)}</p>
 ${businessChart32(b)}
 ${b.chart?.length?`<label class="daily47">По дням <output>${esc(b.chart.at(-1)[0])} · ${rub(b.chart.at(-1)[1])}</output>
 <input type="range" aria-label="Результат по дням" min="0" max="${b.chart.length-1}" value="${b.chart.length-1}" oninput="const row=myBiz36(${id}).chart[this.value];this.previousElementSibling.textContent=row[0]+' · '+rub(row[1])"></label>`:''}
 ${b.records.map(([d,r,c,w,f,v,impact])=>`<details><summary>${d} · ${sign(r-c-w-f)}</summary><p>Продажи ${rub(r)} · содержание ${rub(c)} · услуги ${rub(w)} · менеджер ${rub(f)}</p><small>Индекс спроса ${impact} · оценка числа клиентов ${v}</small></details>`).join('')||'<p>Подробности появятся после первого дневного расчёта. Все операции доступны в журнале.</p>'}`)
}
function vote36(id){
 const b=myBiz36(id)
 sheet(`<h2>Ценовая политика</h2><p>Тариф изменится, когда за него проголосуют владельцы более 50% акций. При продаже доли голоса сбрасываются.</p>
 ${Object.entries(S.city.prices).map(([k,[label]])=>`<button class="go" onclick="act({op:'vote',id:${id},tariff:'${k}'})">${esc(label)} · ${(b.vote.find(x=>x[0]===k)?.[1]||0)/100}%</button>`).join('')}`)
}
function branches36(b){
 if(!b.revenue||b.kind==='fc'||!b.mine)return ''
 const cost=Math.floor(S.catalog.find(c=>c.kind===b.kind).price/3)
 return `<h3>Филиалы · ${b.branches.length}/3</h3><small>${b.branches.map(z=>esc(S.city.zones[z])).join(' · ')}</small>
 ${b.branches.length<3?`<p>Открытие оплачиваете вы. Доли не меняются. Филиал добавит 25% спроса района и 20% затрат на содержание.</p>
 <select aria-label="Район филиала" id="branch36">${S.city.zones.map((v,i)=>b.branches.includes(i)||b.plan.zone===i?'':`<option value="${i}">${esc(v)}</option>`).join('')}</select>
 <button onclick="if(confirm('Открыть филиал за ${rub(cost)} из кошелька?'))act({op:'branch',id:${b.id},zone:+$('branch36').value,n:${cost}})">Открыть за ${rub(cost)}</button>`:''}`
}
function manage36(id){
 const b=myBiz36(id),p=b.plan,C=S.city,cost=Math.max(1500,Math.floor(b.invested/40))
 const sellers=S.club.filter(x=>x.plan.ask>0&&C.supply[x.kind]?.includes(b.kind))
 sheet(`<span class="kicker36">${esc(b.name)} · №${id}</span><h2>Управление</h2>
 ${b.owners.length>1?`<div class="rights38">Ваша доля ${pct38(b.mine)} · Совладелец<br>Вывеска и район доступны сразу. Тариф меняется голосованием. Улучшения, услуги, поставки и продажу компании согласуют все владельцы.</div>`:''}
 <label>Вывеска<input id="brand36" maxlength="30" value="${esc(p.brand||b.name)}"></label>
 <label>Район<select id="zone36" onchange="preview36(${id})">${C.zones.map((v,i)=>`<option value="${i}" ${p.zone===i?'selected':''}>${esc(v)}</option>`).join('')}</select></label>
 <label ${b.revenue?'':'hidden'}>Цены<select id="tariff36" onchange="preview36(${id})" ${b.owners.length>1?'disabled':''}>${Object.entries(C.prices).map(([k,[label,price,visit]])=>`<option value="${k}" ${k===p.tariff?'selected':''}>${label} · цена ${price}%</option>`).join('')}</select></label>
 <label ${C.supply[b.kind]?'':'hidden'}>Цена поставки на неделю, ₽ · 0 для отключения<input type="number" inputmode="numeric" id="ask36" value="${p.ask}"></label>
 <p id="preview36"></p>
 <button class="go main" onclick="act({op:'configure',id:${id},name:$('brand36').value,zone:+$('zone36').value,tariff:$('tariff36').value,ask:+$('ask36').value})">Сохранить настройки</button>
 ${b.revenue?`<h3>Команда · ${p.quality} из 3</h3><p>Каждый уровень добавляет 3 пункта спроса. Со второго уровня премиальные цены меньше снижают посещаемость.</p>
 ${p.quality<3?`<button onclick="if(confirm('Обучить команду за ${rub(cost)} из кошелька?'))act({op:'train',id:${id},level:${p.quality},cost:${cost}})">Обучить · ${rub(cost)}</button>`:''}${plans22(b)}`:''}
 ${branches36(b)}
 ${b.delivery?`<p>Поставка от №${b.delivery[0]} до ${esc(b.delivery[2])}</p>`:sellers.length?`<h3>Поставки на 7 дней</h3><small>+14 к спросу. ${S.rules.modern?'Поставщику также идёт 5% выручки. ':''}Оплата из вашего кошелька в кассу поставщика.</small>${sellers.map(x=>`<button class="go" onclick="if(confirm('${b.owners.length>1?'Согласовать поставку? После согласия всех с вашего счёта спишется ':'Заказать поставку за '}${rub(x.plan.ask)}?'))act({op:'supply',id:${id},seller:${x.id},n:${x.plan.ask}})">${esc(x.plan.brand||x.name)} · ${rub(x.plan.ask)}</button>`).join('')}`:''}
 ${b.kind==='bar'?'<h3>Бронь на трансляцию · +20 к спросу</h3>'+(C.broadcasts.map(x=>`<button class="go" onclick="act({op:'broadcast',id:${id},match:${x.id}})">${p.broadcast===x.id?'✓ ':''}${esc(x.title)}</button>`).join('')||'<p>В линии нет предстоящих матчей на сегодня</p>'):''}
 ${b.team?`<h3>Состав и инфраструктура</h3><p>Усиление стоит 50 000 ₽. Стадион добавляет 4 пункта спроса за уровень. Игроки, академия и тренер влияют на результат. Победа добавляет 20 пунктов спроса, поражение снимает 8.</p>
 ${b.team.map((n,i)=>`<div class="row"><span>${C.roles[i]} · ${n}/5</span>${n<5?`<button onclick="if(confirm('Потратить 50 000 ₽ из кошелька?'))act({op:'team',id:${id},role:${i},level:${n}})">+</button>`:''}${i>=3&&n?`<button onclick="if(confirm('Продать игрока за 25 000 ₽?'))act({op:'team',id:${id},role:${i},level:${n},sell:true})">Продать</button>`:''}</div>`).join('')}`:''}`)
 preview36(id)
}
function preview36(id){
 const b=myBiz36(id),C=S.city,[traffic,rent]=C.location[+$('zone36').value],[,price,visitors]=C.prices[$('tariff36').value]
 $('preview36').textContent=b.revenue?`Спрос района ${traffic}%, посещаемость по тарифу ${visitors}%. Содержание основной точки ${rub(Math.floor(b.cost*rent/100))}/день до скидок и услуг. Влияют также конкуренты, новости и рейтинг. Рейтинг растёт за дни с продажами и обучение, снижается при простое.${b.configured?'':' Сохранение подключает городские правила.'}`:'Смена района не меняет правила расчёта комиссии и займов.'
}
// Госзаказ: недельные сценарии клуба с закрытыми заявками команд.
const gov39q=v=>esc(JSON.stringify(v))
let govTeam39=null
function govDot39(){return !!S.gov?.contracts?.some(c=>c.status==='open'&&(c.teams?.length&&!c.mine?.length||c.asks?.some(a=>a.status==='wait')))}
const govSubName39={wait:'ждёт подтверждения',yes:'подтвердил',no:'отказался'}
function govFirm39(id,kind){
 const b=S.club.find(x=>x.id===id)
 const k=kind||b?.kind||''
 return `${ART[k]||'◆'} ${esc(b?.plan?.brand||b?.name||name(k))} №${id}`
}
function govRules39(){
 const r=S.gov.rules
 return `<details class="card"><summary>Как это работает</summary><div class="note">
 <p>Каждый понедельник клуб публикует до двух случайных сценариев. Сценарий появляется, только если его могут взять хотя бы две команды.</p>
 <p>Заявки закрытые до среды 20:00 по Москве. Чужие цены не видны.</p>
 <p>Команда это совместный холдинг или один игрок с компаниями, где он основной владелец вне холдингов.</p>
 <p>В роли ставятся свои бизнесы или бизнесы других игроков на подряд. Подряд должен подтвердить владелец до конца приёма заявок, иначе роль считается пустой. Бизнес на подряде получает свою часть оплаты в кассу, а дальше она делится по его долям. Цену заявки владелец подряда не видит.</p>
 <p>Один бизнес занимает одну роль. Роль можно оставить пустой, тогда ${r.missing}% оплаты уходит в фонд клуба.</p>
 <p>Цена от ${r.floor}% бюджета. Побеждает самая низкая цена за весь заказ: для сравнения цену делят на долю оплаты после вычета ${r.missing}% за каждую пустую роль, каждый уровень улучшения участвующих фирм снижает цену в зачёт на ${r.discount}%, максимум на ${r.maxDiscount}%. Один бизнес работает только на одну заявку госзаказа. Если заявка одна, она получит не больше ${r.single}% бюджета.</p>
 <p>Оплата приходит в кассы фирм ${r.parts} равными частями, по одной в день, и делится по долям владельцев. Фирму с активным госзаказом нельзя продать клубу.</p>
 <p>До 3 января открыт только уровень 1. С 4 по 17 января уровни 1 и 2. С 18 января все уровни. Бюджет берётся только из фонда клуба, не больше ${rub(r.cap)}.</p></div></details>`
}
function govOpen39(c){
 const roles=c.roles.map(r=>`<div class="row"><span>${esc(r.name)}</span><small>${r.kinds.map(k=>(ART[k.kind]||'')+' '+esc(k.name)).join(', ')}</small></div>`).join('')
 const mine=(c.mine||[]).map(b=>{
  const team=S.gov.teams.find(t=>t.key===b.team)
  return `<div class="sum"><div class="row"><b>Ваша заявка${team?' · '+esc(team.name):''}</b><b class="gold">${rub(b.price)}</b></div>
  ${bid45(b)}
  ${c.roles.map((r,i)=>{const id=b.roles[i],st=id&&b.subs?.[id]
   return `<div class="row"><small>${esc(r.name)}</small><small>${id?govFirm39(id):'Без исполнителя'}${st?` · подряд, <span class="${st==='yes'?'up':st==='no'?'down':'gold'}">${govSubName39[st]||''}</span>`:''}</small></div>`}).join('')}
  <div class="acts"><button onclick="govSheet39(${c.id},${gov39q(b.team)})">Изменить</button><button onclick="govCancel39(${c.id},${gov39q(b.team)})">Отозвать</button></div></div>`}).join('')
 const asks=(c.asks||[]).map(a=>`<div class="sum"><div class="row"><b>Подряд для ${esc(a.teamName)}</b><small class="${a.status==='yes'?'up':a.status==='no'?'down':'gold'}">${a.status==='wait'?'ждёт ответа':a.status==='yes'?'вы подтвердили':'вы отказались'}</small></div>
  <small>${govFirm39(a.biz,a.kind)} на роль «${esc(a.role)}». Оплата за роль придёт в кассу бизнеса.</small>
  <div class="acts">${a.status!=='yes'?`<button class="main" onclick="govSub39(${c.id},${gov39q(a.team)},${a.biz},true)">Подтвердить</button>`:''}${a.status!=='no'?`<button onclick="govSub39(${c.id},${gov39q(a.team)},${a.biz},false)">Отказаться</button>`:''}</div></div>`).join('')
 const free=(c.teams||[]).filter(k=>!(c.mine||[]).some(b=>b.team===k))
 const foot=mine+(free.length?`<button class="go main" onclick="govSheet39(${c.id},${gov39q(free[0])})">Подать заявку</button>`:c.mine?.length?'':'<p class="note">Ни один ваш бизнес не подходит под роли этого сценария.</p>')
 return `<div class="card"><div class="row"><b>${esc(c.title)}</b><span class="tag on">Уровень ${c.tier}</span></div>
 <div class="row" style="margin-top:6px"><span>Бюджет</span><b class="gold">${rub(c.budget)}</b></div>
 <small>Заявки до ${dt(c.deadline)} МСК · Заявок: ${c.bids}</small>
 <div style="margin-top:10px">${roles}</div>${asks}${foot}</div>`
}
function govDone39(c){
 if(c.status==='void')return `<div class="card"><div class="row"><b>${esc(c.title)}</b><span class="tag">Не состоялся</span></div><small>Заявок не было, бюджет перенесён на следующую неделю.</small></div>`
 const parts=S.gov.rules.parts,paid=(c.firms||[]).reduce((n,f)=>n+(f.paid||0),0)
 return `<div class="card" ${c.ours?'style="border-color:var(--gold)"':''}><div class="row"><b>${esc(c.title)}</b><span class="tag ${c.ours?'on':''}">${c.status==='done'?'Исполнен':'Выполняется'}</span></div>
 <div class="row" style="margin-top:6px"><span>Победитель${c.ours?' · ваша команда':''}</span><b>${esc(c.winner)}</b></div>
 ${c.price!=null?`<div class="row"><span>Цена</span><b>${rub(c.price)}</b></div>
 <div class="row"><span>Оплата фирмам</span><b>${rub(c.firmsPay)}</b></div>`:'<small>Цена закрыта: её видит только команда-победитель</small>'}
 ${c.price!=null&&c.pay>c.firmsPay?`<small>В фонд за пустые роли ${rub(c.pay-c.firmsPay)}</small>`:''}
 <div style="margin-top:10px"><div class="row"><small>Выплаты ${c.parts}/${parts}${c.start?' · с '+esc(c.start):''}</small><small>${c.price!=null?rub(paid):''}</small></div><div class="bar"><i style="width:${Math.min(100,c.parts/parts*100)}%"></i></div></div>
 <div style="margin-top:8px">${(c.firms||[]).map(f=>`<div class="row"><small>${esc(f.role)}</small><small>${govFirm39(f.id,f.kind)}${f.sub?' · подряд':''}${f.gone?' · выбыл':''}</small></div>`).join('')}</div></div>`
}
function gov39(){
 const G=S.gov
 if(!G)return ''
 const open=G.contracts.filter(c=>c.status==='open'),past=G.contracts.filter(c=>c.status!=='open')
 return `<section class="card"><span class="kicker36">ГОСЗАКАЗ КЛУБА</span><button class="go" onclick="city45('works')">Площадки и история · 3D</button><h2>${G.tier>1?'Открыты уровни 1–'+G.tier:'Открыт уровень 1'}</h2>
 <small>${G.close>S.now?'Заявки до '+dt(G.close)+' МСК':'Приём заявок закрыт'} · новые сценарии ${dt(G.next)}</small>
 ${G.carry>0?`<p>Перенос с прошлой недели: <b>${rub(G.carry)}</b></p>`:''}</section>
 ${open.length?`<div class="sec"><h2>Открытые</h2><small>${open.length}</small></div>${open.map(c=>`<div id="gov45_${c.id}">${govOpen39(c)}</div>`).join('')}`:''}
 ${past.length?`<div class="sec"><h2>Итоги</h2></div>${past.map(c=>`<div id="gov45_${c.id}">${govDone39(c)}</div>`).join('')}`:''}
 ${G.contracts.length?'':'<div class="card empty">На этой неделе госзаказов нет. Сценарии появляются по понедельникам, если их могут взять хотя бы две команды.</div>'}
 ${govRules39()}`
}
function govSheet39(id,team){
 const c=S.gov.contracts.find(x=>x.id===id),teams=S.gov.teams.filter(t=>c.teams.includes(t.key))
 const T=teams.find(t=>t.key===team)||teams[0]
 if(!T)return
 govTeam39=T.key
 const bid=c.mine.find(b=>b.team===T.key),r=S.gov.rules
 sheet(`<span class="kicker36">ГОСЗАКАЗ · УРОВЕНЬ ${c.tier}</span><h2>${esc(c.title)}</h2>
 <p class="mute" style="font-size:13.5px">Бюджет ${rub(c.budget)} · заявки до ${dt(c.deadline)} МСК</p>
 ${teams.length>1?`<label>Команда<select id="team39" onchange="govSheet39(${c.id},this.value)">${teams.map(t=>`<option value="${esc(t.key)}" ${t.key===T.key?'selected':''}>${esc(t.name)}${t.holding?' · холдинг':''}</option>`).join('')}</select></label>`:`<p>Команда · <b>${esc(T.name)}</b></p>`}
 ${c.roles.map((role,i)=>{
  const kinds=role.kinds.map(k=>k.kind),cur=bid?.roles[i]
  const opts=T.firms.filter(f=>kinds.includes(f.kind)&&(!f.busy||f.id===cur))
  const subs=(S.gov.club||[]).filter(f=>f.team!==T.key&&kinds.includes(f.kind)&&(!f.busy||f.id===cur))
  return `<label style="display:block;margin-top:10px"><small>${esc(role.name)}</small><select data-role39="${i}" onchange="govCalc39(${c.id})"><option value="">Без исполнителя (${r.missing}% в фонд)</option>${opts.map(f=>`<option value="${f.id}" ${f.id===cur?'selected':''}>${govFirm39(f.id,f.kind)} · ${f.level} ур.</option>`).join('')}${subs.length?`<optgroup label="Подряд, нужно подтверждение владельца">${subs.map(f=>`<option value="${f.id}" ${f.id===cur?'selected':''}>${govFirm39(f.id,f.kind)} · ${f.level} ур. · ${esc(f.teamName)}</option>`).join('')}</optgroup>`:''}</select></label>`}).join('')}
 <label style="display:block;margin-top:10px"><small>Цена, ₽ · от ${rub(c.floor)} до ${rub(c.budget)}</small><input id="price39" type="number" inputmode="numeric" min="${c.floor}" max="${c.budget}" value="${bid?.price||''}" placeholder="Например, ${Math.round(c.budget*.8)}" oninput="govCalc39(${c.id})"></label>
 <p class="note">Если заявка окажется единственной, оплата составит не больше ${rub(c.single)} (${r.single}% бюджета).</p>
 <div class="sum" id="calc39"></div><div class="err" id="err39"></div>
 <button class="go main" onclick="sendGov39(${c.id})">Отправить заявку</button>`)
 govCalc39(id)
}
function govPick39(){return [...document.querySelectorAll('[data-role39]')].map(s=>s.value?+s.value:null)}
function govCalc39(id){
 const c=S.gov.contracts.find(x=>x.id===id),T=S.gov.teams.find(t=>t.key===govTeam39),r=S.gov.rules
 const roles=govPick39(),ids=roles.filter(Boolean)
 const levels=ids.reduce((n,i)=>n+Math.max(0,((S.gov.club||[]).find(f=>f.id===i)||T.firms.find(f=>f.id===i))?.level-1||0),0)
 const outside=ids.filter(i=>!T.firms.some(f=>f.id===i)).length
 const d=Math.min(r.maxDiscount,r.discount*levels),price=parseInt($('price39').value)||0
 const empty=roles.length-ids.length
 $('calc39').innerHTML=`<div class="row"><span>Скидка за уровни</span><b>${d}%</b></div><div class="row"><span>${outside?'При согласии подрядчиков':'Цена в зачёт'}</span><b>${price&&ids.length?rub(Math.round(Math.floor(price*(100-d)*100/(100-r.missing*empty))/100)):'—'}</b></div>${empty?`<small>Пустых ролей: ${empty}. В фонд уйдёт ${r.missing}% оплаты за каждую.</small>`:''}${outside?`<small style="display:block">Подряд: ${outside}. Без подтверждения владельца до конца приёма заявок роль будет пустой.</small>`:''}${price>c.budget?'<small class="down">Цена выше бюджета</small>':''}`
 return {roles,ids,price}
}
async function sendGov39(id){
 const c=S.gov.contracts.find(x=>x.id===id),{roles,ids,price}=govCalc39(id),err=$('err39')
 if(!ids.length){err.textContent='Поставьте хотя бы один свой бизнес в роль';return}
 if(new Set(ids).size!==ids.length){err.textContent='Один бизнес может занять только одну роль';return}
 if(price<c.floor||price>c.budget){err.textContent='Укажите цену от '+rub(c.floor)+' до '+rub(c.budget);return}
 try{await act({op:'govBid',contract:id,team:govTeam39,price,roles},true);closeSheet()}catch(e){err.textContent=e.message}
}
function govSub39(id,team,biz,yes){
 if(confirm(yes?'Подтвердить подряд? Бизнес будет занят этим госзаказом, если команда выиграет.':'Отказаться от подряда?'))act({op:'govSub',contract:id,team,biz,yes})
}
function govCancel39(id,team){
 if(confirm('Отозвать заявку на госзаказ?'))act({op:'govCancel',contract:id,team})
}

function look45(id){
 const j=S.city.joint,t=j.towers.find(x=>x.id===id)
 if(!t||!j.groups.some(g=>g.id===id))return
 const select=(name,rows,v)=>`<select id="${name}">${rows.map((n,i)=>`<option value="${i}" ${i===v?'selected':''}>${esc(n)}</option>`).join('')}</select>`
 sheet(`<span class="kicker36">Штаб-квартира · ур. ${t.tier}/5</span><h2>${esc(t.name)}</h2>
  <label>Архитектура${select('style45',j.styles,t.style)}</label>
  <label>Подсветка${select('color45',j.colors,t.color)}</label>
  <p>Высота зависит от стоимости компаний. Следующие уровни открываются при 500 тыс., 2 млн, 10 млн и 50 млн игровых ₽.</p>
  <p>После согласия всех партнёров изменения увидит весь клуб. Оформление бесплатное.</p>
  <button class="go main" onclick="act({op:'jointLook',h:${id},style:+$('style45').value,color:+$('color45').value})">Предложить партнёрам</button>`)
}
function city45(selection='map'){
 if(!S?.city)return
 p28Scene({mode:'city',read:()=>S,selection,go:async(op,a,id)=>{
  if(op==='reload'){await load();city45();return}
  if(op==='firm')return S.mine.some(f=>f.id===id)?manage36(id):building22(a,id)
  if(op==='style')return look45(a)
  if((op==='hq'||op==='board')&&a){
   const h=S.city.joint.groups.find(g=>g.id===a)
   if(h)return office45(a,op)
  }
  if(op==='hq'||op==='board'){
   page36('group')
   document.querySelector(op==='board'?'.council38':`[data-joint="${a}"]`)?.scrollIntoView({block:'start'})
   return
  }
  if(op==='gov'){
   page36('gov')
   document.getElementById('gov45_'+a)?.scrollIntoView({block:'center'})
   return
  }
  if(op==='own')return page36('own')
  if(['sport','stocks','games'].includes(op))location.replace('/'+(op==='games'?'club':op)+hash36)
 }})
}
let arrive45=new URLSearchParams(location.search).has('city')
function bid45(v){
 const amount=v.score==null?'нет исполнителей':rub(Math.round(v.score/100))
 return `<small>Подтверждено ролей ${v.ready.filter(Boolean).length}/${v.roles.length} · скидка ${v.discount}%</small>
 <div class="row"><span>В зачёт сейчас</span><b>${amount}</b></div>
 <small>Фирмам при победе до ${rub(v.ceiling)} · при единственной заявке до ${rub(v.single)}. Расчёт на текущий состав. Подал ${esc(v.by)}.</small>`
}

function office45(id,selection){
 const get=()=>{
  const joint=S.city.joint
  const group=joint.groups.find(g=>g.id===id)
  if(!group)return null
  return {group,decisions:joint.decisions.filter(q=>q.h===id||q.companies.some(c=>group.companies.some(f=>f.id===c.id)))}
 }
 p28Scene({mode:'world',kind:'office',selection,read:get,go:(op,n)=>{
  if(op==='exterior')return city45('h'+id)
  if(op==='style')return look45(id)
  if(op==='company'&&S.mine.some(f=>f.id===n))return manage36(n)
  page36('group')
  const target=document.querySelector(op==='decision'?`[data-proposal="${n}"]`:`[data-joint="${id}"]`)
  target?.scrollIntoView({block:'center'})
 }})
}
