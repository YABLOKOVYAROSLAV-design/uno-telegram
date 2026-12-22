// Server-priced purchases. The confirmation handler retains the displayed quote.
function treasuryPanel(g) {
 const group=S.corp?.groups?.find(x=>x.h===g.id)
 if(!group)return ''
 const vote=S.corp.decisions.find(x=>x.h===g.id)
 if(vote){
  const count=vote.parts.filter(p=>p.yes).length
  return `<section class="sum" data-treasury-vote="${vote.id}">
   <span class="kicker36">${vote.agreed?'ВАШ ГОЛОС УЧТЁН':'НУЖЕН ВАШ ГОЛОС'} · ${count}/${vote.parts.length}</span>
   <h3>${esc(vote.name)} · ${rub(vote.cost)}</h3>
   <small>${esc(vote.author)} · до ${dt(vote.expires)} МСК</small>
   <button class="main go" onclick="treasuryReview(${g.id},-1)">Условия покупки</button></section>`
 }
 if(!group.offers.length)return `<div class="rights38">Для покупки из резерва нужны свободное предприятие и минимум два партнёра. На каждого плательщика должно приходиться от ${rub(10000)}.</div>`
 return `<button class="go main" data-treasury="${g.id}" onclick="treasuryOffers(${g.id})">Купить из резерва · ${group.offers.length}</button>`
}

function treasuryOffers(h) {
 const group=S.corp.groups.find(x=>x.h===h)
 if(!group)return
 sheet(`<span class="kicker36">КАЗНА ХОЛДИНГА</span><h2>Совместная покупка</h2>
  <p>Расходы распределяются пропорционально взносам в резерв. Выберите предприятие, чтобы проверить расчёт.</p>
  ${group.offers.map((x,i)=>`<button class="firm38" data-offer="${esc(x.kind)}" onclick="treasuryReview(${h},${i})">
   <span class="mark38">${ART[x.kind]||'◆'}</span><span>${esc(x.name)}<small>${rub(x.cost)}${x.discount?' · скидка 10%':''} · ваша доля ${pct38(x.parts.find(p=>p.me).pct)}</small></span><b>›</b></button>`).join('')}`)
 $('dlg').scrollTop=0
}

function treasuryReview(h,index) {
 const group=S.corp.groups.find(x=>x.h===h)
 const voting=index===-1
 const offer=voting?S.corp.decisions.find(x=>x.h===h):group?.offers[index]
 if(!group||!offer)return
 const mine=offer.parts.find(x=>x.me)
 const remaining=group.members.find(x=>x.me).amount-mine.n
 const disabled=voting&&(offer.agreed||!offer.available)
 sheet(`<span class="kicker36">${voting?'ГОЛОСОВАНИЕ':'ПРОВЕРКА ПОКУПКИ'}</span>
  <h2>${esc(offer.name)} · ${rub(offer.cost)}</h2>
  ${offer.discount?`<p>Скидка за совместную покупку · ${rub(offer.discount)}</p>`:''}
  <section class="sum" data-corp-terms>
   <small>Партнёр · расход · новая доля</small>
   ${offer.parts.map(x=>`<div class="row" style="flex-wrap:wrap"><span style="overflow-wrap:anywhere">${voting?(x.yes?'✓ ':'○ '):''}${x.me?'Вы':esc(x.name)}</span><b>${rub(x.n)} · ${pct38(x.pct)}</b></div>`).join('')}
  </section>
  <div class="rights38">${mine.n?`Из вашего взноса спишется ${rub(mine.n)}. Останется ${rub(remaining)}. Ваша доля в новом предприятии · ${pct38(mine.pct)}.`:'Из вашего взноса ничего не спишется. Доли в новом предприятии у вас не будет.'}</div>
  <p>Нужно согласие всех ${voting?'до '+dt(offer.expires)+' МСК':'в течение 72 часов'}. Изменение резерва или состава холдинга отменит заявку. Доли в остальных компаниях сохранятся.</p>
  ${voting&&!offer.available?'<p>Предприятие сейчас недоступно. Можно отменить предложение.</p>':''}
  ${disabled?'':`<button id="treasuryAccept" class="main go">${voting?'Одобрить покупку':'Предложить покупку'}</button>`}
  <button id="treasuryBack" class="go">${voting?(offer.agreed?'Отменить предложение':'Отклонить покупку'):'К списку предприятий'}</button>`)
 $('dlg').scrollTop=0
 if(!disabled)$('treasuryAccept').onclick=()=>act(voting?
    {op:'corpVote',proposal:offer.id,yes:true}:
    {op:'corpBuy',h,kind:offer.kind,parts:Object.fromEntries(offer.parts.map(p=>[p.id,p.n]))})
 $('treasuryBack').onclick=()=>{
  if(!voting)return treasuryOffers(h)
  if(confirm('Закрыть предложение для всех партнёров?'))act({op:'corpVote',proposal:offer.id,yes:false})
 }
}
