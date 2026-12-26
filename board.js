function hqScene(g,angle=0){
 const height=[0,0,33,45,59,76,88][Math.min(6,g.companies.length)]
 const theta=Math.PI*(angle+32)/180
 function xyz(x,y,z){
  const a=x*Math.cos(theta)-y*Math.sin(theta),b=x*Math.sin(theta)+y*Math.cos(theta)
  return [150+a,110+b*.41-z]
 }
 const pts=points=>points.map(a=>xyz(...a).map(n=>n.toFixed(1)).join(',')).join(' ')
 let mesh=[]
 function face(points,fill,stroke='#7aa0bb',width=.45){
  return '<polygon points="'+pts(points)+'" fill="'+fill+'" stroke="'+stroke+'" stroke-width="'+width+'"/>'
 }
 const floor=face([[-72,-72,0],[72,-72,0],[72,72,0],[-72,72,0]],'#172e43')
 for(let x=-1;x<=1;x++)for(let y=-1;y<=1;y++){
  const main=!x&&!y, cx=x*45,cy=y*45,s=main?17:11,h=main?height:9+((x*4+y+8)%5)*4
  const p=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([i,j])=>[cx+i*s,cy+j*s])
  let faces=''
  p.forEach((v,i)=>{
   let w=p[(i+1)%4]
   if(xyz(...v,0)[0]<=xyz(...w,0)[0])return
   let plane=(z,k)=>[[...v,z],[...w,z],[...w,k],[...v,k]]
   faces+=face(plane(0,h),i%2?'#1f455b':'#305c79')
   for(let z=4;z<h-3;z+=5)faces+=face(plane(z,z+1.6),main?'#ffd990':'#79c1c6','none')
  })
  faces+=face(p.map(a=>[...a,h]),main?'#e7c68e':'#6793a5')
  mesh.push({depth:xyz(cx,cy,0)[1],faces})
 }
 return '<svg viewBox="0 0 300 175" width="100%" aria-hidden="true">'+floor+mesh.sort((a,b)=>a.depth-b.depth).map(x=>x.faces).join('')+'</svg>'
}
function boardPanel(g){
 const r=S.board?.groups.find(x=>x.h===g.id)
 if(!r)return ''
 const company=id=>g.companies.find(b=>b.id===id)
 const flow=r.flows.map(f=>{
  const a=company(f.seller),b=company(f.buyer)
  const state=f.state==='blocked'?'Общие владельцы · поставка недоступна':f.state==='active'?'Договор действует':f.state==='busy'?'Уже есть поставщик':!f.ask?'Цена не задана':rub(f.ask)+' за 7 дней'
  return `<p>${esc(a.name)} → ${esc(b.name)}<br><small>${state}</small></p>
  ${f.state==='free'&&b.mine&&f.ask?`<button onclick="flowDeal(${b.id},${a.id},${f.ask})">Предложить поставку</button>`:''}`
 }).join('')
 const max=Math.max(1,...g.companies.map(b=>Math.abs(b.profit)))
 return `<div class="board45">
 <details><summary>Штаб-квартира · №${r.rank} из ${S.board.count} по итогу недели</summary>
 <button class="sky45" aria-label="Повернуть штаб-квартиру" onclick="this.dataset.angle=(Number(this.dataset.angle)||0)+30;this.innerHTML=hqScene({companies:{length:${g.companies.length}}},+this.dataset.angle)">${hqScene(g)}</button>
 <small>Нажми для поворота. Высота центральной башни зависит от числа компаний.</small></details>
 <div class="row"><small>Оценка компаний</small><b>${rub(r.value)}</b></div>
 <div class="row"><small>Мне из касс за неделю</small><b>${rub(r.gross)}</b></div>
 <details><summary>Доход и реинвестирование · ${r.rate}%</summary>
 <p>С начала учёта на этой неделе из касс поступило ${rub(r.gross)}. Из них в личный резерв направлено ${rub(r.saved)}, в кошелёк осталось ${rub(r.gross-r.saved)}. Прямые выплаты от поставок сюда не входят.</p>
 ${g.companies.map(b=>`<div class="row"><span>${esc(b.name)}</span><b class="${cls(b.profit)}">${sign(b.profit)}</b></div><div class="track45"><i style="width:${100*Math.abs(b.profit)/max}%;background:${b.profit<0?'#ff7b88':'#5bd9bc'}"></i></div>`).join('')}
 <p>Какая часть твоих будущих выплат из касс останется в резерве? Новые взносы отменяют ожидающие решения о покупке и спонсорстве.</p>
 <div class="chips">${[0,20,40,70,100].map(n=>`<button ${r.rate===n?'disabled':''} onclick="if(confirm('Направлять ${n}% выплат из касс в свой резерв?'))act({op:'reinvestPolicy',h:${g.id},rate:${n}})">${n}%</button>`).join('')}</div></details>
 <details><summary>Совет директоров</summary>
 ${r.roles.map(x=>`<div class="row"><span>${x.me?'Вы':esc(x.name)}</span><b>${esc(x.role||'Совладелец')}</b></div>`).join('')}
 <p>Выбери свою зону ответственности. Все партнёры должны согласиться. Права на управление и доли сохраняются.</p>
 <select aria-label="Моя должность" id="role45_${g.id}">${S.board.roles.map(x=>`<option>${esc(x)}</option>`).join('')}</select>
 <button class="go" onclick="act({op:'boardRole',h:${g.id},role:$('role45_${g.id}').value})">Предложить свою кандидатуру</button></details>
 <details><summary>Цепочки поставок · ${r.flows.length}</summary>${flow||'<p>Пока нет совместимых предприятий. Например, ферма может поставлять продукцию в пиццерию.</p>'}</details>
 </div>`
}
function flowDeal(id,seller,n){
 if(confirm('С твоего кошелька спишется '+rub(n)+' за 7 дней. Поставщик получит 5% выручки покупателя. При нескольких владельцах нужно согласование. Продолжить?'))act({op:'supply',id,seller,n})
}
