"""Ёлочный базар (Новогодний сезон, волна 2): three seasonal stalls in different districts of the club city.

- A stall costs 150 000 ₽, bought whole or pooled with partners (the pool stays open 24 hours). The money goes to the
  club fund. One player, and one holding (joint38), may hold a share in one stall only. Stalls are sold until
  6 January 23:59.
- Profit: 13 000 ₽ a day times the demand of that calendar day (DEMAND below), +30% with the one upgrade
  «Гирлянды» (40 000 ₽ to the fund, full price: the season sale does not apply), and the strongest season boost
  (shop, pass, mega-boost, the tree's +20%) on top. No Госзаказ. A day is paid out after it ends, to the owners
  of that moment by shares, like the automatic cash desk of every business (1 ❄ per 1 000 ₽ like any kassa).
  The day of the purchase counts in full.
- Co-owners with at least 25% get one collection toy a day while the stall works.
- On 8 January 23:59 the club buys every stall back for 90 000 ₽ from the fund, split by shares (the garlands are
  not refunded). The stall with the highest season profit gets 50 000 ₽ more from the fund at that moment and its
  owners the title «Ёлочный король». An owner can sell the stall to the club earlier for the same 90 000 ₽
  (co-owners all agree within 24 hours) or sell a share to another player at any time.
- Every ruble the club pays here comes from the fund (season.pay_from_fund); nothing is minted except the daily
  profit, which is business income like every other firm's.

Stalls are a separate table rather than business kinds, so the business rules that must not apply (resale at 80%,
Госзаказ, the season sale, districts and suppliers) cannot reach them.
"""
import bank
import season
from bank import first, need

PRICE, BUYOUT, KING = 150_000, 90_000, 50_000
GARLAND, GARLAND_PCT = 40_000, 30
BASE = 13_000
POOL_HOURS, VOTE_HOURS, OFFER_HOURS = 24, 24, 48
MIN_PLEDGE = 10_000
TOY_BP = 2500
BUY_LAST = '2027-01-06'
BUY_UNTIL = bank.midnight(BUY_LAST) + bank.DAY - 1      # 06.01.2027 23:59:59 МСК
STALLS = {1: ('Базар у Пруда', 'Набережная'), 2: ('Базар на Площади', 'Центр'), 3: ('Базар в Парке', 'Спальный')}
# Demand by calendar day, in tenths: the peak is 30–31 December, the club buys the stalls back on 8 January.
DEMAND = {'2026-12-26': 10, '2026-12-27': 11, '2026-12-28': 12, '2026-12-29': 14, '2026-12-30': 18, '2026-12-31': 20,
          '2027-01-01': 6, '2027-01-02': 8, '2027-01-03': 8, '2027-01-04': 7, '2027-01-05': 7, '2027-01-06': 9,
          '2027-01-07': 12, '2027-01-08': 5}
FIRST_DAY = '2026-12-26'


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS season_stall(id INTEGER PRIMARY KEY,c INTEGER,slot INTEGER,status TEXT NOT NULL DEFAULT 'free',
        garland INTEGER NOT NULL DEFAULT 0,opened INTEGER,last TEXT,revenue INTEGER NOT NULL DEFAULT 0,king INTEGER NOT NULL DEFAULT 0,
        UNIQUE(c,slot));
    CREATE TABLE IF NOT EXISTS season_stall_share(stall INTEGER,u TEXT,bp INTEGER NOT NULL CHECK(bp>0 AND bp<=10000),PRIMARY KEY(stall,u));
    CREATE TABLE IF NOT EXISTS season_stall_pool(id INTEGER PRIMARY KEY,stall INTEGER,c INTEGER,starter TEXT,t INTEGER,
        status TEXT NOT NULL DEFAULT 'open');
    CREATE TABLE IF NOT EXISTS season_stall_pledge(pool INTEGER,u TEXT,n INTEGER NOT NULL CHECK(n>0),t INTEGER,PRIMARY KEY(pool,u));
    CREATE TABLE IF NOT EXISTS season_stall_day(stall INTEGER,d TEXT,demand INTEGER,garland INTEGER,boost INTEGER,profit INTEGER,
        t INTEGER,PRIMARY KEY(stall,d));
    CREATE TABLE IF NOT EXISTS season_stall_vote(stall INTEGER,act TEXT,u TEXT,t INTEGER,PRIMARY KEY(stall,act,u));
    CREATE TABLE IF NOT EXISTS season_stall_offer(id INTEGER PRIMARY KEY,stall INTEGER,c INTEGER,seller TEXT,buyer TEXT,bp INTEGER,
        price INTEGER,t INTEGER,status TEXT NOT NULL DEFAULT 'open');
    CREATE TABLE IF NOT EXISTS season_stall_log(id INTEGER PRIMARY KEY,stall INTEGER,t INTEGER,kind TEXT,n INTEGER,label TEXT);
    """)


def money(n):
    return season.money(n)


def demand(d):
    """Demand of a day in tenths (10 = ×1,0)."""
    return DEMAND.get(d, 10)


def ratio(n):
    return n / 10


def days(a, b):
    """ISO days from a to b inclusive."""
    from datetime import date, timedelta
    x, y = date.fromisoformat(a), date.fromisoformat(b)
    return [(x + timedelta(days=i)).isoformat() for i in range((y - x).days + 1)]


def ensure(db, c):
    for slot in STALLS:
        db.execute('INSERT OR IGNORE INTO season_stall(c,slot) VALUES(?,?)', (c, slot))


def row(db, sid):
    cols = ('id', 'c', 'slot', 'status', 'garland', 'opened', 'last', 'revenue', 'king')
    r = db.execute('SELECT ' + ','.join(cols) + ' FROM season_stall WHERE id=?', (sid,)).fetchone()
    return dict(zip(cols, r)) if r else None


def stall_name(db, sid):
    slot = first(db, 'SELECT slot FROM season_stall WHERE id=?', sid)
    return STALLS[slot][0] if slot else 'Ёлочный базар'


def holders(db, sid):
    """{user: basis points}, the biggest holder first."""
    return dict(db.execute('SELECT u,bp FROM season_stall_share WHERE stall=? ORDER BY bp DESC,rowid', (sid,)))


def split(n, shares):
    parts = {u: n * bp // 10000 for u, bp in shares.items()}
    if parts:
        parts[next(iter(parts))] += n - sum(parts.values())
    return parts


def log(db, sid, t, kind, n, label):
    db.execute('INSERT INTO season_stall_log(stall,t,kind,n,label) VALUES(?,?,?,?,?)', (sid, t, kind, n, label))


def stall(db, c, sid):
    need(type(sid) is int, 'Выбери базар')
    s = row(db, sid)
    need(s and s['c'] == c, 'Базар не найден')
    return s


def boost_target(db, c, u, sid):
    s = row(db, sid)
    need(s and s['c'] == c and s['status'] == 'live', 'Базар не найден')
    need(u in holders(db, sid), 'Буст можно повесить только на базар, где у тебя есть доля')
    return dict(s, name=STALLS[s['slot']][0], kind='bazaar')


def boost(db, s, at):
    return season.boost_pct(db, dict(c=s['c'], id=-s['id']), at, list(holders(db, s['id'])))


def profit(d, garland, boost_):
    return BASE * demand(d) // 10 * (100 + (GARLAND_PCT if garland else 0)) // 100 * (100 + boost_) // 100


def partners(db, c, u):
    """The player and everyone who shares a holding (joint38) with them."""
    try:
        rows = db.execute("""SELECT DISTINCT m2.u FROM joint_member38 m JOIN joint38 g ON g.id=m.h
                             JOIN joint_member38 m2 ON m2.h=m.h WHERE g.c=? AND m.u=?""", (c, u)).fetchall()
    except Exception:
        rows = []
    return {u} | {x for x, in rows}


def taken(db, c, u, sid):
    """Why u cannot take a share of stall sid (one stall per player and per holding), or None."""
    people = partners(db, c, u)
    for x in people:
        other = first(db, """SELECT s.id FROM season_stall_share h JOIN season_stall s ON s.id=h.stall
                             WHERE s.c=? AND h.u=? AND s.status='live' AND s.id<>?""", c, x, sid)
        if not other:
            other = first(db, """SELECT p.stall FROM season_stall_pledge l JOIN season_stall_pool p ON p.id=l.pool
                                 WHERE p.c=? AND l.u=? AND p.status='open' AND p.stall<>?""", c, x, sid)
        if other:
            return ('У тебя уже есть доля в другом базаре' if x == u else
                    f'В твоём холдинге уже есть другой базар ({season.name_of(db, c, x)})') + ': один базар на игрока и холдинг'
    return None


def can_buy(db, t):
    return season.active(db, t) and t <= BUY_UNTIL


def pay(db, c, u, n, t, label):
    bank.collect_user(db, c, u, t)       # an overdue debt is taken first, like before any new spending
    need(first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u) >= n, 'В кошельке не хватает ' + money(n))
    bank.log(db, c, u, t, 'biz', n, -n, label)


def open_pool(db, sid):
    return first(db, "SELECT id FROM season_stall_pool WHERE stall=? AND status='open'", sid)


def pledges(db, pid):
    return dict(db.execute('SELECT u,n FROM season_stall_pledge WHERE pool=? ORDER BY t,rowid', (pid,)))


def found(db, c, s, shares, t):
    """The stall opens for its new owners; the 150 000 ₽ are already paid and go to the fund."""
    db.execute("UPDATE season_stall SET status='live',opened=?,last=NULL WHERE id=?", (t, s['id']))
    db.execute('DELETE FROM season_stall_share WHERE stall=?', (s['id'],))
    for u, bp in shares.items():
        db.execute('INSERT INTO season_stall_share VALUES(?,?,?)', (s['id'], u, bp))
    bank.to_fund(db, c, next(iter(shares)), t, 'biz', PRICE, 'Ёлочный базар · покупка')
    name = STALLS[s['slot']][0]
    owners = ', '.join(season.name_of(db, c, u) + (f' ({bp / 100:g}%)' if len(shares) > 1 else '') for u, bp in shares.items())
    log(db, s['id'], t, 'open', PRICE, 'Открытие · ' + owners)
    season.post(db, c, f'🎄 {owners} {"открыли" if len(shares) > 1 else "открыл(а)"} {name} за {money(PRICE)}. '
                       f'Сегодня спрос ×{ratio(demand(season.day(t))):g}, до 8 января базар приносит прибыль, потом клуб выкупит его за {money(BUYOUT)}.')


def buy(db, c, u, sid, t):
    need(can_buy(db, t), 'Ёлочные базары продаются до 6 января 23:59')
    s = stall(db, c, sid)
    need(s['status'] == 'free', 'Этот базар уже куплен')
    need(not open_pool(db, sid), 'По этому базару уже идёт складчина')
    why = taken(db, c, u, sid)
    need(not why, why)
    pay(db, c, u, PRICE, t, STALLS[s['slot']][0] + ' · покупка')
    found(db, c, s, {u: 10000}, t)
    return STALLS[s['slot']][0] + ' теперь твой'


def pool_start(db, c, u, sid, n, t):
    need(can_buy(db, t), 'Ёлочные базары продаются до 6 января 23:59')
    s = stall(db, c, sid)
    need(s['status'] == 'free', 'Этот базар уже куплен')
    need(not open_pool(db, sid), 'Складчина уже открыта')
    why = taken(db, c, u, sid)
    need(not why, why)
    need(type(n) is int and MIN_PLEDGE <= n < PRICE, f'Взнос от {money(MIN_PLEDGE)} и меньше полной цены')
    pid = db.execute('INSERT INTO season_stall_pool(stall,c,starter,t) VALUES(?,?,?,?)', (sid, c, u, t)).lastrowid
    season.post(db, c, f'🤝 {season.name_of(db, c, u)} собирает складчину на {STALLS[s["slot"]][0]} за {money(PRICE)}. '
                       f'Сбор партнёров идёт {POOL_HOURS} часа, присоединяйтесь в хабе сезона, вкладка «Базар».')
    return pledge(db, c, u, pid, n, t)


def pledge(db, c, u, pid, n, t):
    need(can_buy(db, t), 'Ёлочные базары продаются до 6 января 23:59')
    need(type(pid) is int, 'Выбери складчину')
    p = db.execute("SELECT stall,t FROM season_stall_pool WHERE id=? AND c=? AND status='open'", (pid, c)).fetchone()
    need(p, 'Складчина уже закрыта')
    sid, opened = p
    need(t < opened + POOL_HOURS * 3600, 'Сбор партнёров закончился')
    why = taken(db, c, u, sid)
    need(not why, why)
    have = pledges(db, pid)
    left = PRICE - sum(have.values())
    need(type(n) is int and n >= min(MIN_PLEDGE, left), f'Взнос от {money(min(MIN_PLEDGE, left))}')
    n = min(n, left)
    s = row(db, sid)
    pay(db, c, u, n, t, STALLS[s['slot']][0] + ' · взнос в складчину')
    db.execute('INSERT INTO season_stall_pledge VALUES(?,?,?,?) ON CONFLICT(pool,u) DO UPDATE SET n=n+excluded.n', (pid, u, n, t))
    have = pledges(db, pid)
    paid = sum(have.values())
    if paid < PRICE:
        return f'Взнос {money(n)} принят. Осталось собрать {money(PRICE - paid)}'
    shares = {x: v * 10000 // paid for x, v in sorted(have.items(), key=lambda kv: -kv[1])}
    shares[next(iter(shares))] += 10000 - sum(shares.values())
    db.execute("UPDATE season_stall_pool SET status='done' WHERE id=?", (pid,))
    found(db, c, s, shares, t)
    return STALLS[s['slot']][0] + ' куплен складчиной'


def unpledge(db, c, u, pid, t, reason='Возврат взноса'):
    need(type(pid) is int, 'Выбери складчину')
    n = first(db, """SELECT l.n FROM season_stall_pledge l JOIN season_stall_pool p ON p.id=l.pool
                     WHERE l.pool=? AND l.u=? AND p.c=? AND p.status='open'""", pid, u, c)
    need(n, 'Взноса нет')
    bank.log(db, c, u, t, 'biz', n, n, 'Ёлочный базар · ' + reason.lower())
    db.execute('DELETE FROM season_stall_pledge WHERE pool=? AND u=?', (pid, u))
    if not pledges(db, pid):
        db.execute("UPDATE season_stall_pool SET status='cancel' WHERE id=?", (pid,))
    return 'Взнос возвращён'


def expire(db, c, t):
    """Pools older than 24 hours, and every pool after the last day of sales, give the pledges back."""
    for pid, opened in db.execute("SELECT id,t FROM season_stall_pool WHERE c=? AND status='open'", (c,)).fetchall():
        if t >= opened + POOL_HOURS * 3600 or t > BUY_UNTIL:
            for u in list(pledges(db, pid)):
                unpledge(db, c, u, pid, t, 'Складчина не собрана' if t <= BUY_UNTIL else 'Продажа базаров закончилась')
            db.execute("UPDATE season_stall_pool SET status='cancel' WHERE id=?", (pid,))
    db.execute("UPDATE season_stall_offer SET status='expired' WHERE c=? AND status='open' AND t<?", (c, t - OFFER_HOURS * 3600))
    db.execute('DELETE FROM season_stall_vote WHERE t<? AND stall IN (SELECT id FROM season_stall WHERE c=?)', (t - VOTE_HOURS * 3600, c))


# ---------------------------------------------------------------- daily profit

def accrue(db, s, until, t):
    """Pay every finished day of a live stall up to day 'until' (inclusive) to its owners of now."""
    if s['status'] != 'live':
        return 0
    start = season.day(s['opened']) if s['last'] is None else None
    if start is None:
        from datetime import date, timedelta
        start = (date.fromisoformat(s['last']) + timedelta(days=1)).isoformat()
    start = max(start, FIRST_DAY, season.day(season.started(db)))
    until = min(until, season.LAST_DAY)
    if start > until:
        return 0
    total = 0
    shares = holders(db, s['id'])
    name = STALLS[s['slot']][0]
    for d in days(start, until):
        at = min(bank.midnight(d) + bank.DAY - 1, season.END)
        b = boost(db, s, at)
        n = profit(d, s['garland'], b)
        if not db.execute('INSERT OR IGNORE INTO season_stall_day VALUES(?,?,?,?,?,?,?)',
                          (s['id'], d, demand(d), s['garland'], b, n, t)).rowcount:
            continue
        total += n
        label = f'{name} · {d[8:10]}.{d[5:7]} · спрос ×{ratio(demand(d)):g}' + (' · гирлянды' if s['garland'] else '') + (f' · буст +{b}%' if b else '')
        for u, part in split(n, shares).items():
            if part:
                bank.log(db, s['c'], u, t, 'biz', part, part, label)
                season.kassa(db, s['c'], u, at, part)
        for u, bp in shares.items():
            if bp >= TOY_BP:
                season.give_toy(db, s['c'], u, at, 'bazaar', 'stall:' + d)
        log(db, s['id'], t, 'day', n, label)
    db.execute('UPDATE season_stall SET last=?,revenue=revenue+? WHERE id=?', (until, total, s['id']))
    return total


def close_stall(db, c, s, t, label):
    """The club buys a stall back for 90 000 ₽ from the fund, split by shares. Returns {uid: rubles paid}."""
    shares = holders(db, s['id'])
    paid = {}
    for u, part in split(BUYOUT, shares).items():
        paid[u] = season.pay_from_fund(db, c, u, part, t, f'stallbuy:{s["id"]}:{t}', label, floor=False)
    return paid


def free(db, s):
    """The stall goes back to the club, shares, votes and offers are gone. The next owners start from scratch:
    no garlands, and the profit race counts only their own season profit."""
    db.execute("UPDATE season_stall SET status='free',opened=NULL,last=NULL,garland=0,revenue=0 WHERE id=?", (s['id'],))
    db.execute('DELETE FROM season_stall_share WHERE stall=?', (s['id'],))
    db.execute('DELETE FROM season_stall_vote WHERE stall=?', (s['id'],))
    db.execute("UPDATE season_stall_offer SET status='cancel' WHERE stall=? AND status='open'", (s['id'],))


def tick(db, c, t):
    """From season.tick every 30 s: pools, daily profit, and the close on 8 January 23:59."""
    ensure(db, c)
    expire(db, c, t)
    yesterday = season.day(t - bank.DAY)
    for sid, in db.execute("SELECT id FROM season_stall WHERE c=? AND status='live' ORDER BY slot", (c,)).fetchall():
        accrue(db, row(db, sid), yesterday, t)
    if t > season.END and season.flag(db, c, 'bazaar:close', t):
        close(db, c, t)


def close(db, c, t):
    live = []
    for sid, in db.execute("SELECT id FROM season_stall WHERE c=? AND status='live' ORDER BY slot", (c,)).fetchall():
        accrue(db, row(db, sid), season.LAST_DAY, t)
        live.append(row(db, sid))
    if not live:
        return None
    king = max(live, key=lambda s: (s['revenue'], -s['slot']))
    lines = ['🎄 Ёлочные базары закрылись. Клуб выкупил их за ' + money(BUYOUT) + ' каждый из фонда.']
    for s in sorted(live, key=lambda x: -x['revenue']):
        shares = holders(db, s['id'])
        paid = close_stall(db, c, s, t, f"{STALLS[s['slot']][0]} · выкуп клубом 8 января")
        bonus = 0
        if s is king and s['revenue'] > 0:
            for u, part in split(KING, shares).items():
                bonus += season.pay_from_fund(db, c, u, part, t, f'stallking:{s["id"]}', f"{STALLS[s['slot']][0]} · «Ёлочный король»")
                db.execute('INSERT OR IGNORE INTO season_owned VALUES(?,?,?,?)', (c, u, 'king', t))
            db.execute('UPDATE season_stall SET king=1 WHERE id=?', (s['id'],))
        log(db, s['id'], t, 'close', sum(paid.values()) + bonus, 'Выкуп клубом')
        owners = ', '.join(season.name_of(db, c, u) for u in shares)
        lines.append(f"{'👑 ' if s is king and s['revenue'] > 0 else ''}{STALLS[s['slot']][0]} · {owners} · прибыль за сезон {money(s['revenue'])}"
                     + (f' · +{money(bonus)} и титул «Ёлочный король»' if bonus or (s is king and s['revenue'] > 0) else ''))
        db.execute("UPDATE season_stall SET status='closed' WHERE id=?", (s['id'],))
    season.post(db, c, '\n'.join(lines))
    return king['id']


# ---------------------------------------------------------------- owners' decisions

def owner(db, c, u, sid):
    s = stall(db, c, sid)
    need(s['status'] == 'live', 'Базар не работает')
    need(u in holders(db, sid), 'Это не твой базар')
    return s


def agreed(db, s, u, act, t):
    """Record u's yes for act; True once every current owner said yes within 24 hours."""
    db.execute('INSERT OR REPLACE INTO season_stall_vote VALUES(?,?,?,?)', (s['id'], act, u, t))
    yes = {x for x, in db.execute('SELECT u FROM season_stall_vote WHERE stall=? AND act=? AND t>=?', (s['id'], act, t - VOTE_HOURS * 3600))}
    return set(holders(db, s['id'])) <= yes


def garland(db, c, u, sid, t):
    need(season.active(db, t), 'Сезон закрыт')
    s = owner(db, c, u, sid)
    need(not s['garland'], '«Гирлянды» уже висят')
    accrue(db, s, season.day(t - bank.DAY), t)      # finished days are paid as they were, without garlands
    s = row(db, sid)
    shares = holders(db, sid)
    if len(shares) > 1 and not agreed(db, s, u, 'garland', t):
        return 'Голос за «Гирлянды» учтён. Нужно согласие всех совладельцев в течение 24 часов'
    parts = split(GARLAND, shares)
    for x, n in parts.items():
        bank.collect_user(db, c, x, t)
        need(first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, x) >= n, f'У {season.name_of(db, c, x)} не хватает {money(n)} на свою долю')
    name = STALLS[s['slot']][0]
    for x, n in parts.items():
        if n:
            bank.log(db, c, x, t, 'biz', n, -n, name + ' · «Гирлянды»')
    bank.to_fund(db, c, u, t, 'biz', GARLAND, name + ' · «Гирлянды»')
    db.execute('UPDATE season_stall SET garland=1 WHERE id=?', (sid,))
    db.execute("DELETE FROM season_stall_vote WHERE stall=? AND act='garland'", (sid,))
    log(db, sid, t, 'garland', GARLAND, '«Гирлянды» +30% выручки')
    return f'«Гирлянды» висят: +{GARLAND_PCT}% выручки'


def sell(db, c, u, sid, t):
    """Sell the stall to the club before 8 January for 90 000 ₽ from the fund; co-owners all agree."""
    need(season.active(db, t), 'Сезон закрыт')
    s = owner(db, c, u, sid)
    shares = holders(db, sid)
    if len(shares) > 1 and not agreed(db, s, u, 'sell', t):
        return 'Голос за продажу клубу учтён. Нужно согласие всех совладельцев в течение 24 часов'
    accrue(db, s, season.day(t - bank.DAY), t)
    name = STALLS[s['slot']][0]
    paid = close_stall(db, c, row(db, sid), t, name + ' · продажа клубу')
    log(db, sid, t, 'sold', sum(paid.values()), 'Продан клубу')
    free(db, s)
    season.post(db, c, f'🎄 {name} продан клубу за {money(sum(paid.values()))}. Его снова можно купить до 6 января.')
    return f'{name} продан клубу за {money(sum(paid.values()))}'


def offer(db, c, u, sid, buyer, pct, price, t):
    need(season.active(db, t), 'Сезон закрыт')
    owner(db, c, u, sid)
    have = holders(db, sid)[u]
    need(type(pct) is int and 1 <= pct and pct * 100 <= have, 'Можно продать до ' + str(have // 100) + '%')
    need(type(price) is int and 0 <= price <= 10_000_000, 'Проверь цену')
    buyer = str(buyer)
    need(buyer != u and first(db, 'SELECT 1 FROM b11_user WHERE c=? AND u=?', c, buyer), 'Выбери игрока')
    db.execute('INSERT INTO season_stall_offer(stall,c,seller,buyer,bp,price,t) VALUES(?,?,?,?,?,?,?)', (sid, c, u, buyer, pct * 100, price, t))
    return f'Предложение отправлено: {season.name_of(db, c, buyer)}'


def answer(db, c, u, oid, yes, t):
    need(type(oid) is int, 'Выбери предложение')
    o = db.execute("SELECT stall,seller,buyer,bp,price,t FROM season_stall_offer WHERE id=? AND c=? AND status='open'", (oid, c)).fetchone()
    need(o, 'Предложение уже закрыто')
    sid, seller, buyer, bp, price, opened = o
    need(u in (seller, buyer), 'Это не твоё предложение')
    if not yes:
        db.execute('UPDATE season_stall_offer SET status=? WHERE id=?', ('cancel' if u == seller else 'declined', oid))
        return 'Предложение снято' if u == seller else 'Ты отказался(ась)'
    need(u == buyer, 'Ждём ответа покупателя')
    need(season.active(db, t) and opened >= t - OFFER_HOURS * 3600, 'Предложение истекло')
    s = owner(db, c, seller, sid)
    accrue(db, s, season.day(t - bank.DAY), t)      # finished days go to the owners of those days
    shares = holders(db, sid)
    need(shares.get(seller, 0) >= bp, 'У продавца уже нет этой доли')
    if buyer not in shares:
        why = taken(db, c, buyer, sid)
        need(not why, why)
    name = STALLS[s['slot']][0]
    if price:
        pay(db, c, buyer, price, t, f'{name} · покупка доли {bp // 100}%')
        bank.log(db, c, seller, t, 'biz', price, price, f'{name} · продажа доли {bp // 100}%')
    if shares[seller] == bp:
        db.execute('DELETE FROM season_stall_share WHERE stall=? AND u=?', (sid, seller))
    else:
        db.execute('UPDATE season_stall_share SET bp=bp-? WHERE stall=? AND u=?', (bp, sid, seller))
    db.execute('INSERT INTO season_stall_share VALUES(?,?,?) ON CONFLICT(stall,u) DO UPDATE SET bp=bp+excluded.bp', (sid, buyer, bp))
    db.execute("UPDATE season_stall_offer SET status='done' WHERE id=?", (oid,))
    db.execute('DELETE FROM season_stall_vote WHERE stall=?', (sid,))      # earlier votes never pass to the buyer
    left = holders(db, sid).get(seller, 0)
    db.execute("UPDATE season_stall_offer SET status='cancel' WHERE stall=? AND seller=? AND status='open' AND bp>?", (sid, seller, left))
    log(db, sid, t, 'share', price, f'{season.name_of(db, c, seller)} → {season.name_of(db, c, buyer)}: {bp // 100}% за {money(price)}')
    season.post(db, c, f'🤝 {season.name_of(db, c, buyer)} купил(а) {bp // 100}% · {name} у {season.name_of(db, c, seller)} за {money(price)}')
    return f'Доля {bp // 100}% теперь твоя'


# ---------------------------------------------------------------- capital and view

def capital(db, c, u):
    """Shares at the buyout value and open pledges, for the club capital."""
    try:
        shares = first(db, """SELECT coalesce(sum(h.bp),0) FROM season_stall_share h JOIN season_stall s ON s.id=h.stall
                              WHERE s.c=? AND h.u=? AND s.status='live'""", c, u)
        pool = first(db, """SELECT coalesce(sum(l.n),0) FROM season_stall_pledge l JOIN season_stall_pool p ON p.id=l.pool
                            WHERE p.c=? AND l.u=? AND p.status='open'""", c, u)
    except Exception:
        return 0
    return BUYOUT * shares // 10000 + pool


def calendar(t):
    today = season.day(t)
    return [dict(day=d, demand=ratio(demand(d)), tenths=demand(d), past=d < today, today=d == today) for d in days(FIRST_DAY, season.LAST_DAY)]


def ahead(t):
    """Profit a stall bought now makes until it closes (no garland, no boost)."""
    today = season.day(t)
    return sum(BASE * demand(d) // 10 for d in days(max(today, FIRST_DAY), season.LAST_DAY)) if today <= season.LAST_DAY else 0


def view(db, c, u, t):
    ensure(db, c)
    today = season.day(t)
    from datetime import date, timedelta
    tomorrow = (date.fromisoformat(today) + timedelta(days=1)).isoformat()
    stalls = []
    mine = None
    for sid, in db.execute('SELECT id FROM season_stall WHERE c=? ORDER BY slot', (c,)).fetchall():
        s = row(db, sid)
        shares = holders(db, sid)
        b = boost(db, s, t) if s['status'] == 'live' else 0
        pid = open_pool(db, sid)
        pool = None
        if pid:
            opened = first(db, 'SELECT t FROM season_stall_pool WHERE id=?', pid)
            have = pledges(db, pid)
            pool = dict(id=pid, t=opened, ends=opened + POOL_HOURS * 3600, left=PRICE - sum(have.values()),
                        people=[dict(id=x, name=season.name_of(db, c, x), n=n) for x, n in have.items()], mine=have.get(u, 0))
        votes = {}
        for act, x in db.execute('SELECT act,u FROM season_stall_vote WHERE stall=? AND t>=?', (sid, t - VOTE_HOURS * 3600)):
            votes.setdefault(act, []).append(x)
        if u in shares:
            mine = sid
        today_n = profit(today, s['garland'], b) if s['status'] == 'live' and today <= season.LAST_DAY else 0
        stalls.append(dict(
            id=sid, slot=s['slot'], name=STALLS[s['slot']][0], zone=STALLS[s['slot']][1], status='pool' if pid else s['status'],
            price=PRICE, garland=bool(s['garland']), boost=b, revenue=s['revenue'], today=today_n, king=bool(s['king']),
            owners=[dict(id=x, name=season.name_of(db, c, x), pct=bp / 100) for x, bp in shares.items()],
            mine=shares.get(u, 0) / 100, toyDaily=shares.get(u, 0) >= TOY_BP, pool=pool, votes=votes,
            forecast=dict(profit=ahead(t), buyout=BUYOUT) if s['status'] == 'free' else None,
            canBuy=s['status'] == 'free' and not pid and can_buy(db, t) and not taken(db, c, u, sid),
            why=taken(db, c, u, sid) if s['status'] == 'free' else None))
    race = sorted((x for x in stalls if x['status'] in ('live', 'closed') or x['revenue']), key=lambda x: (-x['revenue'], x['slot']))
    order = {x['id']: i + 1 for i, x in enumerate(race)}
    for x in stalls:
        x['rank'] = order.get(x['id'])
    offers = [dict(id=i, stall=sid, name=stall_name(db, sid), seller=season.name_of(db, c, sl), buyer=season.name_of(db, c, by),
                   out=sl == u, pct=bp / 100, price=p, t=tt, ends=tt + OFFER_HOURS * 3600)
              for i, sid, sl, by, bp, p, tt in db.execute(
                  "SELECT id,stall,seller,buyer,bp,price,t FROM season_stall_offer WHERE c=? AND status='open' AND (seller=? OR buyer=?) ORDER BY id",
                  (c, u, u))]
    return dict(
        open=season.active(db, t), canBuy=can_buy(db, t), buyUntil=BUY_UNTIL, closes=season.END, price=PRICE, buyout=BUYOUT,
        king=KING, kingTitle=season.TITLES['king'], garland=dict(price=GARLAND, pct=GARLAND_PCT), base=BASE,
        poolHours=POOL_HOURS, voteHours=VOTE_HOURS, minPledge=MIN_PLEDGE, toyShare=TOY_BP // 100,
        today=dict(day=today, demand=ratio(demand(today))), tomorrow=dict(day=tomorrow, demand=ratio(demand(tomorrow))),
        peak=dict(days=['2026-12-30', '2026-12-31'], demand=2.0), demand=calendar(t), stalls=stalls,
        race=[dict(id=x['id'], name=x['name'], owners=[o['name'] for o in x['owners']], revenue=x['revenue'], rank=order[x['id']]) for x in race],
        mine=mine, offers=offers)


def api(db, c, u, t, a):
    do = a.get('do')
    sid = a.get('id')
    if do == 'buy':
        return buy(db, c, u, sid, t)
    if do == 'pool':
        return pool_start(db, c, u, sid, a.get('n'), t)
    if do == 'pledge':
        return pledge(db, c, u, a.get('pool'), a.get('n'), t)
    if do == 'unpledge':
        return unpledge(db, c, u, a.get('pool'), t)
    if do == 'garland':
        return garland(db, c, u, sid, t)
    if do == 'sell':
        return sell(db, c, u, sid, t)
    if do == 'offer':
        return offer(db, c, u, sid, a.get('to'), a.get('pct'), a.get('price'), t)
    if do in ('accept', 'decline'):
        return answer(db, c, u, a.get('offer'), do == 'accept', t)
    raise ValueError('Неизвестное действие')
