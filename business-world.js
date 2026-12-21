// City and company controls, loaded inline by game_page.
const hash36=location.hash
let space36=location.search.includes('shares')?'equity':'city',zone36=-1,mapFold35=false,zoom22=1
const hour36=new Date(Date.now()+10800000).getUTCHours()
let night22=hour36<7||hour36>=19, mapZone36=-1
function nav36(){
 return '<nav id="bizNav">'+[['city','Город','tables'],['own','Мои','service'],['shop','Купить','economy'],['equity','Доли','rank'],['group','Холдинг','players']].map(([key,title,icon])=>
 `<button data-go="${key}" onclick="page36('${key}')">${window.navIcon34?.(icon)||''}${title}${key==='own'&&S.offers.some(x=>!x.out)?' •':''}</button>`).join('')+'</nav>'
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
function group36(){
 if(!S.city)return ''
 const g=S.city.group,controlled=S.mine.filter(b=>b.major),a=S.city.auction
 const teamName=id=>esc(id?S.club.find(x=>x.id===id)?.plan?.brand||'Клуб №'+id:'Сборная города')
 const l=S.city.league
 return `<section class="card"><span class="kicker36">ХОЛДИНГ</span><h2>${g?esc(g.badge+' '+g.name):'Объедините компании'}</h2>
 <p>В холдинг входят предприятия, которыми вы управляете. Доли и кассы остаются у их владельцев.</p>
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
 return !b.plan?'':`${b.major?`<button class="main" onclick="manage36(${b.id})">Управлять</button>`:''}<button onclick="report36(${b.id})">Отчёт</button>${b.owners.length>1&&b.revenue?`<button onclick="vote36(${b.id})">Голосование</button>`:''}`
}
const myBiz36=id=>S.mine.find(x=>x.id===id)
function report36(id){
 const b=myBiz36(id),p=b.plan
 sheet(`<span class="kicker36">ОТЧЁТ · №${id}</span><h2>${esc(p.brand||b.name)}</h2>
 <div class="row"><span>Выручка недели</span><b>${rub(b.week_in)}</b></div>
 <div class="row"><span>Расходы</span><b>${rub(b.week_cost)}</b></div>
 <div class="row"><span>Итог</span><b>${sign(b.week_in-b.week_cost)}</b></div>
 <p>Оценка компании ${rub(b.worth)} · 10 000 акций по ${rub(b.worth/10000)}</p>
 ${businessChart32(b)}
 ${b.records.map(([d,r,c,w,f,v,impact])=>`<details><summary>${d} · ${sign(r-c-w-f)}</summary><p>Продажи ${rub(r)} · содержание ${rub(c)} · услуги ${rub(w)} · менеджер ${rub(f)}</p><small>Индекс спроса ${impact} · оценка числа клиентов ${v}</small></details>`).join('')||'<p>Подробности появятся после первого дневного расчёта. Все операции доступны в журнале.</p>'}`)
}
function vote36(id){
 const b=myBiz36(id)
 sheet(`<h2>Ценовая политика</h2><p>Тариф изменится, когда за него проголосуют владельцы более 50% акций. При продаже доли голоса сбрасываются.</p>
 ${Object.entries(S.city.prices).map(([k,[label]])=>`<button class="go" onclick="act({op:'vote',id:${id},tariff:'${k}'})">${esc(label)} · ${(b.vote.find(x=>x[0]===k)?.[1]||0)/100}%</button>`).join('')}`)
}
function branches36(b){
 if(!b.revenue||b.kind==='fc'||b.mine!==100)return ''
 const cost=Math.floor(S.catalog.find(c=>c.kind===b.kind).price/3)
 return `<h3>Филиалы · ${b.branches.length}/3</h3><small>${b.branches.map(z=>esc(S.city.zones[z])).join(' · ')}</small>
 ${b.branches.length<3?`<p>Филиал добавляет четверть спроса своего района и пятую часть затрат на содержание. Расчёт общий с основной точкой.</p>
 <select aria-label="Район филиала" id="branch36">${S.city.zones.map((v,i)=>b.branches.includes(i)||b.plan.zone===i?'':`<option value="${i}">${esc(v)}</option>`).join('')}</select>
 <button onclick="if(confirm('Открыть филиал за ${rub(cost)} из кошелька?'))act({op:'branch',id:${b.id},zone:+$('branch36').value,n:${cost}})">Открыть за ${rub(cost)}</button>`:''}`
}
function manage36(id){
 const b=myBiz36(id),p=b.plan,C=S.city,cost=Math.max(1500,Math.floor(b.invested/40))
 const sellers=S.club.filter(x=>x.plan.ask>0&&C.supply[x.kind]?.includes(b.kind))
 sheet(`<span class="kicker36">${esc(b.name)} · №${id}</span><h2>Управление</h2>
 <label>Вывеска<input id="brand36" maxlength="30" value="${esc(p.brand||b.name)}"></label>
 <label>Район<select id="zone36" onchange="preview36(${id})">${C.zones.map((v,i)=>`<option value="${i}" ${p.zone===i?'selected':''}>${esc(v)}</option>`).join('')}</select></label>
 <label ${b.revenue?'':'hidden'}>Цены<select id="tariff36" onchange="preview36(${id})" ${b.owners.length>1?'disabled':''}>${Object.entries(C.prices).map(([k,[label,price,visit]])=>`<option value="${k}" ${k===p.tariff?'selected':''}>${label} · цена ${price}%</option>`).join('')}</select></label>
 <label ${C.supply[b.kind]?'':'hidden'}>Цена поставки на неделю, ₽ · 0 для отключения<input type="number" inputmode="numeric" id="ask36" value="${p.ask}"></label>
 <p id="preview36"></p>
 <button class="go main" onclick="act({op:'configure',id:${id},name:$('brand36').value,zone:+$('zone36').value,tariff:$('tariff36').value,ask:+$('ask36').value})">Сохранить настройки</button>
 ${b.revenue?`<h3>Команда · ${p.quality} из 3</h3><p>Каждый уровень добавляет 3 пункта спроса. Со второго уровня премиальные цены меньше снижают посещаемость.</p>
 ${p.quality<3?`<button onclick="if(confirm('Обучить команду за ${rub(cost)} из кошелька?'))act({op:'train',id:${id},level:${p.quality},cost:${cost}})">Обучить · ${rub(cost)}</button>`:''}${plans22(b)}`:''}
 ${branches36(b)}
 ${b.delivery?`<p>Поставка от №${b.delivery[0]} до ${esc(b.delivery[2])}</p>`:sellers.length?`<h3>Поставки на 7 дней</h3><small>+14 к спросу. ${S.rules.modern?'Поставщику также идёт 5% выручки. ':''}Оплата из вашего кошелька в кассу поставщика.</small>${sellers.map(x=>`<button class="go" onclick="if(confirm('Заказать поставку за ${rub(x.plan.ask)}?'))act({op:'supply',id:${id},seller:${x.id},n:${x.plan.ask}})">${esc(x.plan.brand||x.name)} · ${rub(x.plan.ask)}</button>`).join('')}`:''}
 ${b.kind==='bar'?'<h3>Бронь на трансляцию · +20 к спросу</h3>'+(C.broadcasts.map(x=>`<button class="go" onclick="act({op:'broadcast',id:${id},match:${x.id}})">${p.broadcast===x.id?'✓ ':''}${esc(x.title)}</button>`).join('')||'<p>В линии нет предстоящих матчей на сегодня</p>'):''}
 ${b.team?`<h3>Состав и инфраструктура</h3><p>Усиление стоит 50 000 ₽. Стадион добавляет 4 пункта спроса за уровень. Игроки, академия и тренер влияют на результат. Победа добавляет 20 пунктов спроса, поражение снимает 8.</p>
 ${b.team.map((n,i)=>`<div class="row"><span>${C.roles[i]} · ${n}/5</span>${n<5?`<button onclick="if(confirm('Потратить 50 000 ₽ из кошелька?'))act({op:'team',id:${id},role:${i},level:${n}})">+</button>`:''}${i>=3&&n?`<button onclick="if(confirm('Продать игрока за 25 000 ₽?'))act({op:'team',id:${id},role:${i},level:${n},sell:true})">Продать</button>`:''}</div>`).join('')}`:''}`)
 preview36(id)
}
function preview36(id){
 const b=myBiz36(id),C=S.city,[traffic,rent]=C.location[+$('zone36').value],[,price,visitors]=C.prices[$('tariff36').value]
 $('preview36').textContent=b.revenue?`Спрос района ${traffic}%, посещаемость по тарифу ${visitors}%. Содержание основной точки ${rub(Math.floor(b.cost*rent/100))}/день до скидок и услуг. Влияют также конкуренты, новости и рейтинг. Рейтинг растёт за дни с продажами и обучение, снижается при простое.${b.configured?'':' Сохранение подключает городские правила.'}`:'Смена района не меняет правила расчёта комиссии и займов.'
}
