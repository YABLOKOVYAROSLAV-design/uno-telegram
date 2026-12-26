"""Co-owned businesses and joint holdings. Called inside the business write transaction."""
import json

import bank
import city
from bank import first, need

BADGES = ('◆', '▲', '✦', '◉', '⬢')
DURATION = 3 * bank.DAY
SPONSOR = 50_000
STYLES = ('Каскад', 'Шпиль', 'Близнецы')
COLORS = ('Мята', 'Янтарь', 'Лёд', 'Коралл')
ACTIONS = ('boardRole','jointLook', 'joint', 'jointIn', 'jointOut', 'jointSponsor', 'jointClose', 'jointAdd', 'jointRemove', 'resolve')
DECISIONS = ('sell', 'upgrade', 'service', 'supply')


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS joint38(
        id INTEGER PRIMARY KEY AUTOINCREMENT,c INTEGER NOT NULL,name TEXT,badge TEXT,sponsor TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS city_hq45(h INTEGER PRIMARY KEY,style INTEGER NOT NULL,color INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS joint38_chat ON joint38(c);
    CREATE TABLE IF NOT EXISTS joint_firm38(biz INTEGER PRIMARY KEY,h INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS joint_firm38_h ON joint_firm38(h);
    CREATE TABLE IF NOT EXISTS joint_member38(
        h INTEGER,u TEXT,amount INTEGER NOT NULL DEFAULT 0 CHECK(amount>=0),PRIMARY KEY(h,u));
    CREATE TABLE IF NOT EXISTS proposal38(
        id INTEGER PRIMARY KEY AUTOINCREMENT,c INTEGER,author TEXT,t INTEGER,body TEXT);
    CREATE INDEX IF NOT EXISTS proposal38_c ON proposal38(c);
    CREATE TABLE IF NOT EXISTS consent38(id INTEGER,u TEXT,yes INTEGER,PRIMARY KEY(id,u));
    """)


def delete_proposal(db, pid):
    db.execute('DELETE FROM consent38 WHERE id=?',(pid,))
    db.execute('DELETE FROM proposal38 WHERE id=?',(pid,))


def pending(db,c):
    return [(i,a,t,json.loads(raw)) for i,a,t,raw in db.execute(
        'SELECT id,author,t,body FROM proposal38 WHERE c=? ORDER BY id',(c,))]


def expire(db,t):
    for i, in db.execute('SELECT id FROM proposal38 WHERE t<=?',(t-DURATION,)).fetchall():
        delete_proposal(db,i)


def reserve(db,c,u):
    return first(db,'''SELECT coalesce(sum(m.amount),0) FROM joint_member38 m JOIN joint38 g ON g.id=m.h
                       WHERE g.c=? AND m.u=?''',c,u)


def members(db,c,h):
    return dict(db.execute('''SELECT m.u,m.amount FROM joint_member38 m JOIN joint38 g ON g.id=m.h
                               WHERE g.c=? AND m.h=? ORDER BY m.u''',(c,h)))


def firms(db,h):
    return [i for i, in db.execute('SELECT biz FROM joint_firm38 WHERE h=? ORDER BY biz',(h,))]


def holding(db,bid):
    return first(db,'SELECT h FROM joint_firm38 WHERE biz=?',bid)


def active(db,c,u,h):
    need(type(h) is int,'Выберите холдинг')
    owners=members(db,c,h)
    need(u in owners,'Вы не состоите в этом холдинге')
    return owners


def invalidate(db,c,h):
    for pid,_,_,body in pending(db,c):
        if body.get('h')==h:
            delete_proposal(db,pid)


def close(db,c,h,t):
    invalidate(db,c,h)
    for u,n in members(db,c,h).items():
        if n:bank.log(db,c,u,t,'biz',n,n,'Возврат взноса · закрытие совместного холдинга')
    db.execute('DELETE FROM city_hq45 WHERE h=?',(h,))
    db.execute('DELETE FROM joint_member38 WHERE h=?',(h,))
    db.execute('DELETE FROM joint_firm38 WHERE h=?',(h,))
    db.execute('DELETE FROM joint38 WHERE id=? AND c=?',(h,c))


def ownership_changed(db,c,bid,t,old_owners):
    """Previous consents never pass to buyers. Keep holdings intact on internal rebalancing."""
    import business as biz
    db.execute('DELETE FROM city_vote WHERE biz=?',(bid,))
    for pid,_,_,body in pending(db,c):
        if bid in body['ids']:delete_proposal(db,pid)
    h=holding(db,bid)
    if not h:return
    if biz.row(db,bid)['status']=='live' and set(biz.holders(db,bid))==set(old_owners):
        return
    db.execute('DELETE FROM joint_firm38 WHERE biz=?',(bid,))
    prune(db,c,h,t)


def prune(db,c,h,t):
    """After a company leaves: close a holding left with one company or one owner, refund members without a share."""
    import business as biz
    ids=firms(db,h)
    owners={x for i in ids for x in biz.holders(db,i)}
    if len(ids)<2 or len(owners)<2:
        close(db,c,h,t)
        return
    invalidate(db,c,h)
    for user,n in members(db,c,h).items():
        if user not in owners:
            if n:bank.log(db,c,user,t,'biz',n,n,'Возврат взноса · выход из холдинга')
            db.execute('DELETE FROM joint_member38 WHERE h=? AND u=?',(h,user))


def in_gov_bid(db,bid):
    """Title of an open госзаказ whose bid uses the company: changing teams then would break that bid."""
    import gov
    for cid,raw in db.execute("SELECT b.contract,b.roles FROM gov_bid b JOIN gov_contract g ON g.id=b.contract WHERE g.status='open'"):
        if bid in json.loads(raw):
            return gov.SCENARIOS[gov.contract(db,cid)['scenario']][1]
    return None


def sponsor_parts(amounts):
    total=sum(amounts.values())
    need(total>=SPONSOR,'В резерве нужно 50 000 ₽')
    parts={u:n*SPONSOR//total for u,n in amounts.items()}
    for u in sorted(parts,key=lambda x:-(amounts[x]*SPONSOR%total))[:SPONSOR-sum(parts.values())]:
        parts[u]+=1
    return parts


def describe(db,c,u,q,t):
    """Only store validated fields. Recompute the same quote before final approval."""
    import business as biz
    op=q['op']
    if op=='boardRole':
        import board
        h,role=q.get('h'),q.get('role')
        people=active(db,c,u,h)
        need(role in board.ROLES,'Выберите должность')
        name=first(db,'SELECT name FROM joint38 WHERE id=?',h)
        return dict(op=op,h=h,ids=firms(db,h),role=role,
                    title=f'{name} · {biz.name_of(db,c,u)} · {role} (без смены прав)'),set(people)
    if op=='joint':
        ids=q.get('ids')
        need(isinstance(ids,list) and len(ids)>=2 and all(type(i) is int for i in ids)
             and len(ids)==len(set(ids)),'Выберите минимум две разные компании')
        name=city.brand(q.get('name'))
        badge=q.get('badge')
        need(badge in BADGES,'Выберите эмблему')
        for bid in ids:
            biz.mine(db,c,u,bid)
            need(not in_gov_bid(db,bid),'Компания участвует в заявке госзаказа. Дождитесь итогов')
            need(not holding(db,bid),'Компания уже входит в совместный холдинг')
        shares={str(i):biz.holders(db,i) for i in ids}
        if 'shares' in q:
            need(q['shares']==shares,'Состав или доли изменились. Обновите страницу')
        people={x for owners in shares.values() for x in owners}
        need(len(people)>=2,'Для совместного холдинга нужен хотя бы один партнёр')
        return dict(op=op,ids=sorted(ids),shares=shares,name=name,badge=badge,title='Создать холдинг «'+name+'»'),people
    if op=='jointLook':
        h=q.get('h')
        voters=active(db,c,u,h)
        style,color=q.get('style'),q.get('color')
        need(type(style) is int and 0<=style<len(STYLES) and type(color) is int and 0<=color<len(COLORS),
             'Выберите архитектуру и цвет')
        return dict(op=op,h=h,ids=firms(db,h),style=style,color=color,
                    title=f'Штаб-квартира · {STYLES[style]} · {COLORS[color]}'),set(voters)
    if op in ('jointAdd','jointRemove'):
        h,bid=q.get('h'),q.get('id')
        amounts=active(db,c,u,h)
        need(type(bid) is int,'Выберите компанию')
        name=first(db,'SELECT name FROM joint38 WHERE c=? AND id=?',c,h)
        gov_title=in_gov_bid(db,bid)
        if op=='jointAdd':
            biz.mine(db,c,u,bid)
            need(not holding(db,bid),'Компания уже входит в совместный холдинг')
            need(not gov_title,f'Компания стоит в заявке госзаказа «{gov_title}». Добавить её можно после итогов в среду')
            shares=biz.holders(db,bid)
            if 'shares' in q:
                need(q['shares']==shares,'Состав или доли изменились. Обновите страницу')
            return dict(op=op,h=h,id=bid,ids=[bid],shares=shares,title='Добавить компанию в «'+name+'»'),set(amounts)|set(shares)
        need(holding(db,bid)==h,'Компания не входит в этот холдинг')
        need(not gov_title,f'Компания стоит в заявке госзаказа «{gov_title}». Вывести её можно после итогов в среду')
        return dict(op=op,h=h,id=bid,ids=[bid],title='Вывести компанию из «'+name+'»'),set(amounts)
    if op in ('jointSponsor','jointClose'):
        h=q.get('h')
        amounts=active(db,c,u,h)
        name,until=db.execute('SELECT name,sponsor FROM joint38 WHERE c=? AND id=?',(c,h)).fetchone()
        body=dict(op=op,h=h,ids=firms(db,h),title='Закрыть «'+name+'» и вернуть взносы')
        if op=='jointClose':
            need(not any(in_gov_bid(db,i) for i in body['ids']),'Дождитесь итогов госзаказа')
        if op=='jointSponsor':
            need(until<bank.day(t+bank.DAY),'Спонсорство ещё действует')
            parts=sponsor_parts(amounts)
            if 'maxCost' in q:
                need(type(q['maxCost']) is int and parts[u]<=q['maxCost'],'Взносы изменились. Обновите страницу')
            body.update(title='«'+name+'» · спонсорство на 28 дней за 50 000 ₽',parts=parts)
        return body,set(amounts)
    bid=q.get('id')
    need(type(bid) is int,'Выберите предприятие')
    b=biz.mine(db,c,u,bid)
    shares=biz.holders(db,bid)
    kind=b['kind']
    spec=biz.KINDS[kind]
    body=dict(op=op,id=bid,ids=[bid])
    if op=='upgrade':
        import season
        levels=biz.levels(kind,bool(bank.economy.started(db,c)))
        need('revenue' in spec and b['level']<len(levels),'Улучшение недоступно')
        full=levels[b['level']][0]
        cost=season.price(db,full,t)   # Новогодняя распродажа; approved after it ends, the upgrade costs the full price
        body.update(level=b['level'],parts=biz.split(cost,shares),
                    title=f"Уровень {b['level']+1} за "+biz.money(cost)+(' · распродажа −30%' if cost<full else ''))
    elif op=='sell':
        need(not first(db,"SELECT 1 FROM pawn_loan WHERE biz=? AND status IN ('live','overdue')",bid),'Сначала должны вернуть все займы')
        import gov
        need(not gov.busy(db,bid),'Бизнес выполняет госзаказ. Продать клубу можно после последней выплаты')
        pct=80 if bank.economy.started(db,c) else biz.RESALE
        body.update(title='Продать компанию клубу за '+biz.money(b['invested']*pct//100)+' с расчётом кассы')
    elif op=='service':
        k,on=q.get('kind'),q.get('on')
        need('revenue' in spec and isinstance(k,str) and k in biz.SERVICES and type(on) is bool,'Выберите услугу')
        need(k!='director' or not bank.economy.started(db,c),'Автосбор уже включён')
        need((k in biz.services(db,bid))!=on,'Услуга уже изменена')
        label,cost=biz.SERVICES[k]
        body.update(kind=k,on=on,title=('Подключить ' if on else 'Отключить ')+label+' · '+biz.money(cost)+'/день')
    elif op=='supply':
        seller,n=q.get('seller'),q.get('n')
        city.supplier(db,c,bid,kind,seller,n)
        need(not city.supply(db,bid,bank.day(t+bank.DAY)),'Уже есть действующая поставка')
        body.update(seller=seller,n=n,parts={u:n},title=f'Поставка от №{seller} на 7 дней · 5% выручки')
    else:
        raise ValueError('Неизвестное решение')
    return body,set(shares)


def propose(db,c,u,q,t):
    body,people=describe(db,c,u,q,t)
    for _,_,_,prev in pending(db,c):
        if not set(body['ids']).intersection(prev['ids']):continue
        if prev['op']==body['op'] or (prev.get('h') and prev.get('h')==body.get('h')):
            raise ValueError('Такое решение уже на согласовании')
    cur=db.execute('INSERT INTO proposal38(c,author,t,body) VALUES(?,?,?,?)',
                   (c,u,t,json.dumps(body,ensure_ascii=False)))
    db.executemany('INSERT INTO consent38 VALUES(?,?,?)',[(cur.lastrowid,x,int(x==u)) for x in sorted(people)])
    return 'Приглашение в разделе «Холдинг»' if q['op']=='joint' else 'Ждём согласия в разделе «Холдинг»'


def resolve(db,c,u,q,t):
    import business as biz
    pid,yes=q.get('proposal'),q.get('yes')
    need(type(pid) is int and type(yes) is bool,'Выберите решение')
    row=db.execute('SELECT author,t,body FROM proposal38 WHERE c=? AND id=?',(c,pid)).fetchone()
    need(row and row[1]+DURATION>t,'Решение уже закрыто')
    author,_,raw=row
    body=json.loads(raw)
    votes=dict(db.execute('SELECT u,yes FROM consent38 WHERE id=?',(pid,)))
    need(u in votes,'Это решение других владельцев')
    if not yes:
        delete_proposal(db,pid)
        return 'Предложение отменено'
    need(not votes[u],'Вы уже согласились')
    current,people=describe(db,c,author,body,t)
    if body['op']=='upgrade':
        # Only the sale price may have changed (the season sale ended): the upgrade then goes at the full price.
        current,body=({k:v for k,v in x.items() if k not in ('parts','title')} for x in (current,body))
    need(current==body and people==set(votes),'Условия изменились. Отмените предложение и создайте новое')
    db.execute('UPDATE consent38 SET yes=1 WHERE id=? AND u=?',(pid,u))
    if sum(votes.values())+1<len(votes):return 'Ваше согласие принято'
    delete_proposal(db,pid)
    op=body['op']
    if op=='boardRole':
        db.execute('INSERT INTO board_policy(h,u,role) VALUES(?,?,?) ON CONFLICT(h,u) DO UPDATE SET role=excluded.role',
                   (body['h'],author,body['role'] if body['role']!='Без должности' else ''))
        return 'Роль согласована. Права и доли сохранены'
    if op=='joint':
        h=db.execute('INSERT INTO joint38(c,name,badge) VALUES(?,?,?)',(c,body['name'],body['badge'])).lastrowid
        db.executemany('INSERT INTO joint_firm38 VALUES(?,?)',[(i,h) for i in body['ids']])
        db.executemany('INSERT INTO joint_member38(h,u) VALUES(?,?)',[(h,x) for x in votes])
        return 'Совместный холдинг создан'
    if op=='jointLook':
        db.execute('INSERT OR REPLACE INTO city_hq45 VALUES(?,?,?)',(body['h'],body['style'],body['color']))
        return 'Облик штаб-квартиры изменён'
    if op=='jointAdd':
        db.execute('INSERT INTO joint_firm38 VALUES(?,?)',(body['ids'][0],body['h']))
        db.executemany('INSERT OR IGNORE INTO joint_member38(h,u) VALUES(?,?)',[(body['h'],x) for x in body['shares']])
        invalidate(db,c,body['h'])
        return 'Компания добавлена в холдинг'
    if op=='jointRemove':
        db.execute('DELETE FROM joint_firm38 WHERE biz=?',(body['ids'][0],))
        prune(db,c,body['h'],t)
        return 'Компания выведена из холдинга'
    if op=='jointClose':
        close(db,c,body['h'],t)
        return 'Холдинг закрыт, взносы возвращены'
    if op=='jointSponsor':
        for x,n in body['parts'].items():
            if n:
                need(db.execute('UPDATE joint_member38 SET amount=amount-? WHERE h=? AND u=? AND amount>=?',
                                (n,body['h'],x,n)).rowcount,'Резерв изменился')
                bank.to_fund(db,c,x,t,'biz',n,'Совместное спонсорство Кубка')
        db.execute('UPDATE joint38 SET sponsor=? WHERE id=?',(bank.day(t+28*bank.DAY),body['h']))
        return 'Спонсорство на 28 дней оформлено'
    return biz.company_decision(db,c,author,body,t,approved=True)


def action(db,c,u,q,t):
    import business as biz
    op=q['op']
    if op=='resolve':return resolve(db,c,u,q,t)
    if op not in ('jointIn','jointOut'):return propose(db,c,u,q,t)
    h,n=q.get('h'),q.get('n')
    owners=active(db,c,u,h)
    need(type(n) is int and 1<=n<=100_000_000,'Проверьте сумму')
    if op=='jointIn':
        biz.pay(db,c,u,n,t,'Взнос в совместный холдинг')
        delta=n
    else:
        need(n<=owners[u],'Можно вывести только свой остаток')
        bank.log(db,c,u,t,'biz',n,n,'Возврат из совместного холдинга')
        delta=-n
    db.execute('UPDATE joint_member38 SET amount=amount+? WHERE h=? AND u=?',(delta,h,u))
    for pid,_,_,body in pending(db,c):
        if body.get('h')==h and body['op']=='jointSponsor':delete_proposal(db,pid)
    return 'Резерв обновлён'


def skyline(db,c):
    """Public silhouettes. Keep individual capital, reserve and pending votes private."""
    import business as biz
    towers=[]
    for h,name,badge,style,color in db.execute("""
        SELECT j.id,j.name,j.badge,coalesce(l.style,0),coalesce(l.color,0)
        FROM joint38 j LEFT JOIN city_hq45 l ON j.id=l.h WHERE j.c=? ORDER BY j.id""",(c,)):
        ids=firms(db,h)
        value=sum(biz.worth(db,biz.row(db,i)) for i in ids)
        tier=1+sum(value>=limit for limit in (500_000,2_000_000,10_000_000,50_000_000))
        towers.append(dict(id=h,name=name,badge=badge,style=style,color=color,tier=tier,ids=ids))
    return towers


def info(db,c,u,t):
    import business as biz
    def company(i):
        b=biz.row(db,i)
        name=city.plan(db,i,b['kind'])['brand'] or biz.KINDS[b['kind']]['name']
        return dict(id=i,name=name,kind=b['kind'],mine=biz.holders(db,i).get(u,0)/biz.unit(db,i),
                    profit=b['week_in']-b['week_cost'] if b['w']==bank.week(t) else 0)
    groups=[]
    for h,name,badge,sponsor in db.execute('''SELECT g.id,g.name,g.badge,g.sponsor FROM joint38 g
                 JOIN joint_member38 m ON m.h=g.id WHERE g.c=? AND m.u=? ORDER BY g.id DESC''',(c,u)):
        amounts=members(db,c,h)
        groups.append(dict(id=h,name=name,badge=badge,sponsor=sponsor,companies=[company(i) for i in firms(db,h)],
            balance=sum(amounts.values()),own=amounts[u],
            members=[dict(name=biz.name_of(db,c,x),amount=n,me=x==u) for x,n in amounts.items()]))
    decisions=[]
    for pid,author,stamp,body in pending(db,c):
        votes=dict(db.execute('SELECT u,yes FROM consent38 WHERE id=? ORDER BY u',(pid,)))
        if u not in votes or stamp+DURATION<=t:continue
        parts=body.get('parts',{})
        title=body['title']
        sale=None
        if body['op']=='upgrade':
            # Shares are paid at the price of the moment of approval: the season sale may end before everyone agrees.
            import season
            try:
                current,_=describe(db,c,author,body,t)
                parts,title=current['parts'],current['title']
            except ValueError:
                pass
            if season.sale_on(db,t):
                sale=dict(pct=season.SALE,ends=season.END)
        decisions.append(dict(id=pid,op=body['op'],h=body.get('h'),title=title,author=biz.name_of(db,c,author),
             expires=stamp+DURATION,agreed=bool(votes[u]),companies=[company(i) for i in body['ids']],sale=sale,
             voters=[dict(name=biz.name_of(db,c,x),yes=bool(v),me=u==x,cost=parts.get(x,0)) for x,v in votes.items()]))
    return dict(groups=groups,decisions=decisions,towers=skyline(db,c),styles=STYLES,colors=COLORS)
