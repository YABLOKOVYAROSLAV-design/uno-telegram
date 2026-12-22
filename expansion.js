function expansionPanel(g){
 const data=S.expansion
 if(!data)return ''
 const rows=data.plans.filter(p=>p.h===g.id)
 const state={internal:'Совет инициатора',sent:'Совет партнёра',declined:'Отклонено',cancelled:'Снято',expired:'Срок истёк',stale:'Состав изменился',agreed:'Намерение согласовано'}
 return `<details><summary>Предложения · ${rows.filter(p=>p.canVote&&!p.voted).length} ждут голоса</summary>
 <p>Только согласование намерений. Балансы и права не меняются. На оба совета отводится 72 часа.</p>
 <button class="go" onclick="expansionSheet(${g.id})">Создать предложение</button>
 ${rows.map(p=>{
 const other=p.h===p.src?p.dst:p.src
 const name=data.groups.find(x=>x.id===other)?.name
 const open=['internal','sent'].includes(p.state)
 return `<article style="overflow-wrap:anywhere;padding:14px 0;border-bottom:1px solid #ffffff25">
 <small>${esc(data.kinds[p.kind])} · ${other?(p.src===p.h?'Кому':'От кого')+' · '+esc(name||'№'+other):'Внутри группы'}</small>
 <h3>${esc(p.title)}</h3><b>${rub(p.amount)} · ${p.days} дн.</b>
 <p>${state[p.state]}${open?' · '+p.count+' из '+p.total+' · до '+new Date(p.deadline*1000).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК':''}</p>
 ${p.canVote?`<div class="acts">${p.voted?'':`<button onclick="expansionVote(${g.id},${p.id},true)">Согласовать</button>`}<button onclick="expansionVote(${g.id},${p.id},false)">${p.src===p.h?'Снять':'Отклонить'}</button></div>`:''}</article>`
 }).join('')}</details>`
}
function expansionSheet(h){
 const peers=S.expansion.groups.filter(x=>x.id!==h)
 sheet(`<h2>Новое предложение</h2>
 <label>Формат<select id="expKind" onchange="expansionTargets()">
 ${Object.entries(S.expansion.kinds).map(([k,v])=>`<option value="${esc(k)}" ${!peers.length&&k==='mega'?'selected':''}>${esc(v)}</option>`).join('')}</select></label>
 <label>Партнёр<select id="expPeer"><option id="expLocal" value="0">Внутренний мегапроект</option>
 ${peers.map(p=>`<option value="${p.id}">${esc(p.name)} · №${p.id}</option>`).join('')}</select></label>
 <label>Объект и условия<input id="expTitle" maxlength="90" placeholder="Например, строительство склада"></label>
 <label>Сумма, виртуальные ₽<input id="expAmount" inputmode="numeric"></label>
 <label>Срок исполнения, дней<input id="expDays" inputmode="numeric" value="14"></label>
 <p>Вы голосуете за предложение. После единогласного решения вашей группы его увидит партнёр. Сделка не исполняется.</p>
 <button class="main go" onclick="act({op:'expandPlan',h:${h},kind:$('expKind').value,title:$('expTitle').value,target:+$('expPeer').value,amount:+$('expAmount').value,days:+$('expDays').value})">На согласование</button>`)
 expansionTargets()
}
function expansionTargets(){
 const local=$('expKind').value==='mega'
 $('expLocal').disabled=!local
 $('expLocal').hidden=!local
 if(!local&&$('expPeer').selectedIndex===0)$('expPeer').selectedIndex=1
}
function expansionVote(h,plan,yes){
 if(confirm(yes?'Поддержать намерение без списаний?':'Закрыть предложение для всех?'))act({op:'expandVote',h,plan,yes})
}
