"""Joint-holding purchases. All writes run within business.act's transaction."""
import json

import bank
import economy
import joint
from bank import need

ACTIONS = ('corpBuy', 'corpVote')
MIN_PART = 10_000


def schema(db):
    # The proposal doubles as a receipt. A change and subsequent reversal must
    # not revive a ballot for an earlier set of contributors or companies.
    db.executescript("""
        CREATE TABLE IF NOT EXISTS corp_purchase (
            id INTEGER PRIMARY KEY AUTOINCREMENT, c INTEGER NOT NULL, h INTEGER NOT NULL,
            author TEXT NOT NULL, expires INTEGER NOT NULL, terms TEXT NOT NULL,
            voters TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', biz INTEGER
        );
        CREATE UNIQUE INDEX IF NOT EXISTS corp_one_open
            ON corp_purchase(c,h) WHERE status='open';
    """)
    for table, event, ref in (
        ('joint_member38','INSERT','NEW'), ('joint_member38','DELETE','OLD'),
        ('joint_member38','UPDATE','OLD'), ('joint_firm38','INSERT','NEW'),
        ('joint_firm38','DELETE','OLD')
    ):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS corp_{table}_{event}
            AFTER {event} ON {table}
            BEGIN
                UPDATE corp_purchase SET status='changed' WHERE h={ref}.h AND status='open';
            END""")


def _allocate(total, weights):
    """Integer largest remainders with a deterministic tie break."""
    base = sum(weights.values())
    parts = {k: total * weight // base for k, weight in weights.items()}
    ranked = sorted(weights, key=lambda k: (-(weights[k] * total % base), k))
    for k in ranked[:total - sum(parts.values())]:
        parts[k] += 1
    return parts


def _available(db,c):
    import business as biz
    taken = {b['kind'] for b in biz.live(db,c)}
    pools = {k for k, in db.execute("SELECT kind FROM biz_pool WHERE c=? AND status='open'", (c,))}
    return set(biz.KINDS) - {'coffee','fc'} - taken - pools


def _quote(amounts, kind, modern):
    import business as biz
    payers = {x:n for x,n in amounts.items() if n}
    if len(payers) < 2:
        return None
    price = biz.KINDS[kind]['price']
    discount = price // 10 if modern and len(payers) >= 3 else 0
    cost = price - discount
    if sum(payers.values()) < cost:
        return None
    parts = _allocate(cost, payers)
    if min(parts.values()) < MIN_PART:
        return None
    scale = biz.SHARE_SCALE
    shares = _allocate(scale, parts)
    if not min(shares.values()):
        return None
    return dict(kind=kind, price=price, discount=discount, cost=cost, scale=scale,
                parts={x:parts.get(x,0) for x in amounts}, shares=shares)


def _display(quote, members, voters=()):
    import business as biz
    parts = [dict(id=m['id'], name=m['name'], me=m['me'], n=quote['parts'][m['id']],
                  pct=quote['shares'].get(m['id'],0)*100/quote['scale'], yes=m['id'] in voters)
             for m in members]
    return dict(kind=quote['kind'], name=biz.KINDS[quote['kind']]['name'], price=quote['price'],
                cost=quote['cost'], discount=quote['discount'], parts=parts)


def info(db,c,u,t):
    import business as biz
    result = dict(groups=[],decisions=[])
    rows = db.execute("""SELECT g.id FROM joint38 g JOIN joint_member38 m ON g.id=m.h
                         WHERE g.c=? AND m.u=? ORDER BY g.id DESC""", (c,u)).fetchall()
    if not rows:
        return result
    available = sorted(_available(db,c), key=lambda k:(biz.KINDS[k]['price'], k))
    modern = economy.started(db,c)
    for h, in rows:
        amounts = joint.members(db,c,h)
        members = [dict(id=x,name=biz.name_of(db,c,x),amount=n,me=x==u) for x,n in amounts.items()]
        offers = []
        row = db.execute("""SELECT id,author,expires,terms,voters FROM corp_purchase
                            WHERE c=? AND h=? AND status='open' AND expires>?""",(c,h,t)).fetchone()
        if row:
            pid,author,expires,terms,voters = row
            quote, votes = json.loads(terms), json.loads(voters)
            entry = _display(quote,members,votes)
            entry.update(id=pid,h=h,author=biz.name_of(db,c,author),expires=expires,
                         agreed=u in votes, available=quote['kind'] in available)
            result['decisions'].append(entry)
        else:
            for kind in available:
                quote = _quote(amounts,kind,modern)
                if quote:
                    offers.append(_display(quote,members))
        result['groups'].append(dict(h=h,members=members,offers=offers))
    return result


def action(db,c,u,q,t):
    import business as biz
    need(q.get('op') in ACTIONS and q.get('requestId'), 'Обновите страницу')
    if q['op'] == 'corpBuy':
        h, kind = q.get('h'), q.get('kind')
        amounts = joint.active(db,c,u,h)
        need(isinstance(kind,str) and kind in _available(db,c), 'Предприятие недоступно')
        quote = _quote(amounts,kind,economy.started(db,c))
        need(quote, 'Для совместной покупки нужны минимум два взноса от 10 000 ₽ и достаточный резерв')
        seen = q.get('parts')
        need(isinstance(seen,dict) and all(type(n) is int for n in seen.values())
             and seen == quote['parts'], 'Суммы изменились. Обновите страницу')
        db.execute("""UPDATE corp_purchase SET status='expired'
                      WHERE c=? AND h=? AND status='open' AND expires<=?""", (c,h,t))
        need(not bank.first(db,"SELECT id FROM corp_purchase WHERE c=? AND h=? AND status='open'",c,h),
             'Покупка уже на согласовании')
        db.execute("""INSERT INTO corp_purchase(c,h,author,expires,terms,voters)
                      VALUES(?,?,?,?,?,?)""", (c,h,u,t+joint.DURATION,json.dumps(quote),json.dumps([u])))
        return 'Покупка предложена. До согласия всех списаний не будет'

    pid, yes = q.get('proposal'), q.get('yes')
    need(type(pid) is int and type(yes) is bool, 'Выберите решение')
    row = db.execute("""SELECT h,terms,voters FROM corp_purchase
                        WHERE c=? AND id=? AND status='open' AND expires>?""",(c,pid,t)).fetchone()
    need(row, 'Голосование закрыто или условия изменились')
    h, terms, raw_votes = row
    amounts = joint.active(db,c,u,h)
    if not yes:
        db.execute("UPDATE corp_purchase SET status='declined' WHERE id=?",(pid,))
        return 'Покупка отменена, взносы сохранены'
    quote, votes = json.loads(terms), json.loads(raw_votes)
    need(u not in votes, 'Вы уже согласились')
    kind = quote['kind']
    need(kind in _available(db,c), 'Предприятие больше недоступно')
    need(quote == _quote(amounts,kind,economy.started(db,c)), 'Условия изменились. Отмените предложение')
    votes.append(u)
    db.execute('UPDATE corp_purchase SET voters=? WHERE id=?',(json.dumps(votes),pid))
    if set(votes) != set(amounts):
        return 'Согласие принято. Ждём остальных участников'

    # Mark done before touching the reserve to avoid self-invalidation by triggers.
    # Any later failure rolls back the vote, funding, company and receipt together.
    need(db.execute("UPDATE corp_purchase SET status='done' WHERE id=? AND status='open'",(pid,)).rowcount,
         'Покупка уже завершена')
    for owner,n in quote['parts'].items():
        if n:
            need(db.execute("""UPDATE joint_member38 SET amount=amount-?
                               WHERE h=? AND u=? AND amount>=?""",(n,h,owner,n)).rowcount,
                 'Резерв изменился')
    bid = biz.found(db,c,kind,quote['shares'],t,quote['discount'])
    db.execute('INSERT INTO joint_firm38(biz,h) VALUES(?,?)',(bid,h))
    db.execute('UPDATE corp_purchase SET biz=? WHERE id=?',(bid,pid))
    joint.invalidate(db,c,h)
    return biz.KINDS[kind]['name'] + ' приобретена из резерва и добавлена в холдинг'
