"""P28 Business: a coffee shop, a bookmaker, slot machines and a pawnshop, owned alone or in shares.

Money rules
- The purchase price and upgrades go to the club fund. Selling back to the club returns 70% of what was invested.
- The coffee shop earns its own revenue minus daily costs.
- The bookmaker and the slot machines earn a share of the turnover of everyone except their owners:
  3% of settled football coupons and 2% of finished casino rounds, with a weekly ceiling.
  Only bets that could at least double count (coupon odds from 1.5, casino rounds with a x2 chance),
  one single per match counts, freebet stakes count at 70%, refunds and void coupons never count.
- The pawnshop lends its own cash to players against their exchange account.
"""
from contextlib import closing
from datetime import datetime, timedelta
from secrets import randbelow
import itertools
import json
import math
import sqlite3
import time

import bank
import economy
import city
import gov
import joint
import season
import corp
import board
import expansion

SHARE_SCALE = 1_000_000
from bank import MSK, need

KINDS = {
    'coffee': dict(name='Кофейня', price=70_000, revenue=(2000,3600), cost=1_300, solo=True,
                   about='Своя выручка каждый день, бывают удачные и неудачные дни'),
    'factory': dict(name='Мастерская', price=185000, cost=3000, revenue=(4700,7600), about='Производство · 4 700–7 600 ₽ в день до расходов'),
    'taxi': dict(name='Таксопарк', price=135000, cost=2200, revenue=(3500,5400), about='Транспорт · 3 500–5 400 ₽ в день до расходов'),
    'store': dict(name='Магазин', price=105000, cost=1800, revenue=(2800,4500), about='Торговля · 2 800–4 500 ₽ в день до расходов'),
    'office': dict(name='Офисный центр', price=280000, cost=3600, revenue=(7000,9200), about='Аренда · 7 000–9 200 ₽ в день до расходов'),
    'book': dict(name='Букмекерская контора', price=350_000, cost=700, rate=300, cap=100_000,
                 about='3% с каждого рассчитанного футбольного купона остальных игроков'),
    'slots': dict(name='Игровые автоматы', price=120_000, cost=430, rate=200, cap=50_000,
                  about='2% с каждой ставки остальных игроков в казино'),
    'pawn': dict(name='Ломбард', price=250_000, cost=285, license=50_000,
                 about='Выдаёт займы до 30 000 ₽ под 4% в неделю под залог бумаг с Биржи'),
}
KINDS.update(city.EXTRA)
LEVELS = [(0, 100, 100), (30_000, 140, 125), (60_000, 180, 150), (115000,215,180), (185000,260,210)]   # upgrade price, revenue %, cost %
REVENUE = (2_000, 3_600)
KASSA_DAYS = 3                      # an unattended coffee shop stops earning after this many days
MANAGER = 15                        # percent of the coffee shop revenue
RESALE = 70                         # percent of the invested money the club pays back
MIN_ODDS = 1.5
FREEBET = 70                        # percent of a freebet stake that counts as turnover
POOL_HOURS = 72
OFFER_HOURS = 48
LOAN_MAX = 30_000
LOAN_RATE = 400                     # basis points per week
LOAN_SHARE = 50                     # percent of the exchange account a loan may reach
STEP_SECONDS = 60


def schema(db):
    city.schema(db)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS biz_market22(offer INTEGER PRIMARY KEY,mode TEXT);
    CREATE TABLE IF NOT EXISTS biz_service(biz INTEGER,kind TEXT,PRIMARY KEY(biz,kind));
    CREATE TABLE IF NOT EXISTS biz(id INTEGER PRIMARY KEY,c INTEGER,kind TEXT,level INTEGER NOT NULL DEFAULT 1,invested INTEGER NOT NULL,
        kassa INTEGER NOT NULL DEFAULT 0,opened INTEGER,tick TEXT,idle INTEGER NOT NULL DEFAULT 0,manager INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'live',w INTEGER,week_in INTEGER NOT NULL DEFAULT 0,week_cost INTEGER NOT NULL DEFAULT 0,total_in INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS biz_c ON biz(c,status);
    CREATE TABLE IF NOT EXISTS biz_share(biz INTEGER,u TEXT,bp INTEGER NOT NULL CHECK(bp>0 AND bp<=10000),PRIMARY KEY(biz,u));
    CREATE TABLE IF NOT EXISTS biz_log(id INTEGER PRIMARY KEY,biz INTEGER,t INTEGER,d TEXT,kind TEXT,n INTEGER,label TEXT);
    CREATE INDEX IF NOT EXISTS biz_log_b ON biz_log(biz,id);
    CREATE TABLE IF NOT EXISTS biz_posted(c INTEGER,w INTEGER,PRIMARY KEY(c,w));
    CREATE TABLE IF NOT EXISTS biz_seen(slip INTEGER PRIMARY KEY,biz INTEGER,n INTEGER);
    CREATE TABLE IF NOT EXISTS biz_pool(id INTEGER PRIMARY KEY,c INTEGER,kind TEXT,starter TEXT,t INTEGER,status TEXT NOT NULL DEFAULT 'open');
    CREATE TABLE IF NOT EXISTS biz_pledge(pool INTEGER,u TEXT,n INTEGER NOT NULL CHECK(n>0),t INTEGER,PRIMARY KEY(pool,u));
    CREATE TABLE IF NOT EXISTS biz_offer(id INTEGER PRIMARY KEY,biz INTEGER,seller TEXT,buyer TEXT,bp INTEGER,price INTEGER,t INTEGER,status TEXT NOT NULL DEFAULT 'open');
    CREATE TABLE IF NOT EXISTS pawn_loan(id INTEGER PRIMARY KEY,biz INTEGER,c INTEGER,u TEXT,n INTEGER,owed INTEGER,paid INTEGER NOT NULL DEFAULT 0,
        t INTEGER,due INTEGER,status TEXT NOT NULL DEFAULT 'live');
    """)
    if 'week_gov' not in {r[1] for r in db.execute('PRAGMA table_info(biz)')}:
        # Госзаказ income of the current week; it is part of week_in but not of the turnover ceiling.
        db.execute('ALTER TABLE biz ADD COLUMN week_gov INTEGER NOT NULL DEFAULT 0')
        db.execute("""UPDATE biz SET week_gov=(SELECT coalesce(sum(l.n),0) FROM biz_log l WHERE l.biz=biz.id
                      AND l.kind='earn' AND l.label LIKE 'Госзаказ «%' AND l.t>=biz.w) WHERE w IS NOT NULL""")
    db.executescript('''
    CREATE TABLE IF NOT EXISTS biz_fine(biz INTEGER,u TEXT,bp INTEGER NOT NULL CHECK(bp>0 AND bp<=1000000),PRIMARY KEY(biz,u));
    CREATE VIEW IF NOT EXISTS biz_ownership AS
      SELECT biz,u,bp,10000 AS scale,rowid AS seq FROM biz_share
      UNION ALL SELECT biz,u,bp,1000000,rowid FROM biz_fine;
    ''')
    gov.schema(db)
    corp.schema(db)
    board.schema(db)
    expansion.schema(db)


def scale(db,bid):
    return SHARE_SCALE if db.execute('SELECT 1 FROM biz_fine WHERE biz=? LIMIT 1',(bid,)).fetchone() else 10000


def unit(db,bid):
    return scale(db,bid)//100


def money(n):
    return f'{n:,}'.replace(',', ' ') + ' ₽'


def today(t):
    return bank.day(t)


def row(db, bid):
    cols = ('id', 'c', 'kind', 'level', 'invested', 'kassa', 'opened', 'tick', 'idle', 'manager', 'status', 'w', 'week_in', 'week_cost', 'total_in', 'week_gov')
    r = db.execute('SELECT ' + ','.join(cols) + ' FROM biz WHERE id=?', (bid,)).fetchone()
    return dict(zip(cols, r)) if r else None


def live(db, c, kind=None):
    sql = "SELECT id FROM biz WHERE c=? AND status='live'" + (' AND kind=?' if kind else '') + ' ORDER BY id'
    return [row(db, i) for i, in db.execute(sql, (c, kind) if kind else (c,))]


def holders(db, bid):
    """{user: basis points}, the biggest holder first."""
    return dict(db.execute('SELECT u,bp FROM biz_ownership WHERE biz=? ORDER BY bp DESC,seq', (bid,)))


def major(db, bid):
    return next(iter(holders(db, bid)), None)


def note(db, b, t, kind, n, label):
    db.execute('INSERT INTO biz_log(biz,t,d,kind,n,label) VALUES(?,?,?,?,?,?)', (b['id'], t, today(t), kind, n, label))


def split(n, shares):
    """n rubles by basis points; the remainder goes to the biggest holder."""
    denominator = sum(shares.values())
    need(denominator in (10000, SHARE_SCALE), "Проверьте сумму долей")
    parts = {u: n * bp // denominator for u, bp in shares.items()}
    if parts:
        parts[next(iter(parts))] += n - sum(parts.values())
    return parts


def name_of(db, c, u):
    return bank.first(db, 'SELECT n FROM b11_user WHERE c=? AND u=?', c, u) or 'Игрок'


def week_of(db, b, t):
    w = bank.week(t)
    if b['w'] != w:
        db.execute('UPDATE biz SET w=?,week_in=0,week_cost=0,week_gov=0 WHERE id=?', (w, b['id']))
        b.update(w=w, week_in=0, week_cost=0, week_gov=0)
    return b


# ---------------------------------------------------------------- daily life

# Optional recurring services use the co-owner decision flow below.
SERVICES = {'ads': ('Маркетолог', 350), 'audit': ('Бухгалтер', 160), 'cover': ('Страховка', 240)}


SERVICES.update(city.STAFF)

def services(db, bid):
    return [k for k, in db.execute('SELECT kind FROM biz_service WHERE biz=?', (bid,))]


def quote22(db, oid, price, opened, t):
    kind = bank.first(db,'SELECT mode FROM biz_market22 WHERE offer=?',oid) or 'sale'
    # Dutch auction, six eight-hour periods. A buyer can only pay the price they saw.
    if kind=='auction':
        price=max(1,price*(100-5*min(5,max(0,t-opened)//28800))//100)
    return kind,price


def listings(db, c, u, t):
    rows = db.execute("""SELECT o.id,o.biz,o.seller,o.bp,o.price,o.t FROM biz_offer o
      JOIN biz b ON b.id=o.biz JOIN biz_ownership s ON s.biz=o.biz AND s.u=o.seller
      WHERE b.c=? AND b.status='live' AND o.status='open' AND o.buyer='*' AND o.t>=?
      AND o.bp<=s.bp ORDER BY o.id DESC""", (c, t-OFFER_HOURS*3600))
    result = []
    for oid,bid,seller,bp,price,opened in rows:
        b = row(db,bid)
        mode,price=quote22(db,oid,price,opened,t)
        if mode=='ipo' and holders(db,bid).get(seller)!=scale(db,bid):
            continue
        result.append(dict(id=oid,biz=bid,mode=mode,name=KINDS[b['kind']]['name'],seller=name_of(db,c,seller),
                           mine=seller==u,pct=bp//unit(db,bid),price=price,expires=opened+OFFER_HOURS*3600,
                           value=worth(db,b)*bp//scale(db,bid),net=b['week_in']-b['week_cost']))
    return result


def publish_share(db, c, u, req, t):
    bid,pct,price = req.get('id'),req.get('pct'),req.get('price')
    need(type(bid) is int, 'Проверь предприятие')
    mine(db,c,u,bid)
    need(type(price) is int and 1<=price<=10**8 and type(pct) is int and pct>0,'Проверь цену и долю')
    listed = bank.first(db,"SELECT coalesce(sum(bp),0) FROM biz_offer WHERE biz=? AND seller=? AND buyer='*' AND status='open' AND t>=?",bid,u,t-OFFER_HOURS*3600)
    need(pct*unit(db,bid)+listed<=holders(db,bid)[u],'Недостаточно свободных долей')
    mode=req.get('mode','sale')
    need(mode in ('ipo','sale','auction'),'Выбери тип размещения')
    if mode=='ipo':
        need(holders(db,bid)[u]==scale(db,bid) and pct<=49 and not listed,'IPO доступно единственному владельцу до 49% без открытых лотов')
        need(not bank.first(db,"SELECT count(*) FROM biz_market22 m JOIN biz_offer o ON o.id=m.offer WHERE o.biz=? AND m.mode='ipo' AND o.status='done'",bid),'IPO уже проходило')
    cur=db.execute("INSERT INTO biz_offer(biz,seller,buyer,bp,price,t) VALUES(?,?,'*',?,?,?)",(bid,u,pct*unit(db,bid),price,t))
    db.execute('INSERT INTO biz_market22 VALUES(?,?)',(cur.lastrowid,mode))
    return 'Доля выставлена на 48 часов'


def spec_for(kind,modern):
    spec=KINDS[kind]
    if not modern:
        return spec
    price=spec['price']
    if 'revenue' in spec:
        factor=160 if price<=300000 else 140 if price<=1000000 else 125 if price<=5000000 else 115
        low,high=[n*factor//100 for n in spec['revenue']]
        traffic,rent=city.LOCATION[city.DEFAULT[kind]] if kind in city.EXTRA else (100,100)
        # Seven ordinary days in the default district, weekend uplift, blogger and downtime.
        estimate=round((low+high)/2*7.4*1.05*traffic/100-7*spec['cost']*rent/100)
        return dict(spec,revenue=(low,high),weeklyNet=estimate,about=f'{money(low)}–{money(high)} в день · расходы {money(spec["cost"])}')
    if 'rate' in spec:
        return dict(spec,cap=price//4,about=f"До {spec['rate']//100}% оборота из проигранных сумм · до {money(price//4)} в неделю")
    return spec


def levels(kind,modern=False):
    if modern:
        return [(KINDS[kind]['price']*pct//100,rev,cost) for pct,(_,rev,cost) in zip((0,30,60,100,150),LEVELS)]
    # Keep old prices. Scale new upgrades so a 25M firm cannot double output for 30k.
    return [(max(n, KINDS[kind]['price']*n//140000), rev, cost) for n, rev, cost in LEVELS] if kind in city.EXTRA else LEVELS


def coffee_day(db, b, d, t):
    modern=economy.started(db,b['c'])
    lv = levels(b['kind'],modern)[b['level'] - 1]
    spec = spec_for(b['kind'],modern)
    low, high = spec['revenue']
    plans = services(db,b['id'])
    traffic, price, rent = city.effect(db,b,d,plans)
    cost = spec['cost'] * lv[2] * rent // 10000
    if not modern and b['idle'] >= KASSA_DAYS and not b['manager'] and 'director' not in plans:
        revenue, label = 0, 'Касса не собрана 3 дня: точка закрыта'
    else:
        revenue = (low + randbelow(high - low + 1)) * lv[1] // 100
        if datetime.fromisoformat(d).weekday() >= 5:
            revenue = revenue * 120 // 100
        revenue = revenue * traffic * price // 10000
        if 'ads' in plans:
            revenue = revenue*115//100
        roll = randbelow(100)
        label = 'Выручка'
        if roll < 10:
            revenue, label = revenue * 2, 'Пришёл блогер: выручка ×2'
        elif roll < ((12 if modern else 14) if 'security' in plans else (15 if modern else 17)):
            revenue, label = (revenue*80//100, 'Страховая выплата') if 'cover' in plans else (0, 'Поломка')
        # Новогодний сезон: the strongest boost on the firm (Гирлянда, pass, mega-boost, the tree's +20%).
        boost = season.boost_pct(db, b, t, holders(db, b['id']))
        if boost and revenue:
            revenue = revenue * (100 + boost) // 100
            label += f' · буст +{boost}%'
    if 'audit' in plans:
        cost = cost*88//100
    if 'lawyer' in plans and label=='Поломка':
        cost //= 2
    wages = sum(SERVICES[k][1] for k in plans)
    cost += wages
    fee = revenue * MANAGER // 100 if b['manager'] and not modern else 0
    contract=city.supply(db,b['id'],d) if modern and revenue else None
    if contract:
        supplier=row(db,contract[0])
        if supplier and supplier['status']=='live' and supplier['c']==b['c']:
            commission=revenue*5//100
            week_of(db,supplier,t)
            cost+=commission
            db.execute('UPDATE biz SET week_in=week_in+?,total_in=total_in+? WHERE id=?',(commission,commission,supplier['id']))
            for owner,amount in split(commission,holders(db,supplier['id'])).items():
                if amount:bank.log(db,b['c'],owner,t,'biz',amount,amount,'Поставки · 5% выручки '+spec['name'])
            note(db,supplier,t,'earn',commission,'Доля выручки · '+spec['name'])
    city.record(db,b,d,revenue,cost-wages,wages,fee,traffic)
    net = revenue - cost - fee
    db.execute('UPDATE biz SET kassa=kassa+?,idle=idle+1,week_in=week_in+?,week_cost=week_cost+?,total_in=total_in+? WHERE id=?',
               (net, revenue, cost + fee, revenue, b['id']))
    note(db, b, t, 'day', net, f'{d[8:10]}.{d[5:7]} · {label} {money(revenue)} · расходы {money(cost + fee)}')


def fixed_day(db, b, d, t):
    cost = KINDS[b['kind']]['cost']
    db.execute('UPDATE biz SET kassa=kassa-?,week_cost=week_cost+? WHERE id=?', (cost, cost, b['id']))
    note(db, b, t, 'cost', -cost, f'{d[8:10]}.{d[5:7]} · аренда и обслуживание')


def collect(db, b, t, auto=False):
    """Pay the cash desk to the holders; a negative desk is charged to them as far as their wallets go."""
    b = row(db, b['id'])
    shares = holders(db, b['id'])
    k = b['kassa']
    if k > 0:
        for u, n in split(k, shares).items():
            if n:
                bank.log(db, b['c'], u, t, 'biz', n, n, KINDS[b['kind']]['name'] + ' · доход' + (' · автоматически' if auto else ''))
                season.kassa(db, b['c'], u, t, n)
                board.reinvest(db,b,u,n,t)
        db.execute('UPDATE biz SET kassa=kassa-?,idle=0 WHERE id=?', (k, b['id']))
        note(db, b, t, 'collect', -k, 'Выплачено владельцам ' + money(k))
    elif k < 0:
        paid = 0
        for u, n in split(-k, shares).items():
            take = min(n, bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', b['c'], u))
            if take:
                bank.log(db, b['c'], u, t, 'biz', take, -take, KINDS[b['kind']]['name'] + ' · покрытие расходов')
                paid += take
        db.execute('UPDATE biz SET kassa=kassa+?,idle=0 WHERE id=?', (paid, b['id']))
        if paid:
            note(db, b, t, 'collect', paid, 'Владельцы покрыли расходы ' + money(paid))
    else:
        db.execute('UPDATE biz SET idle=0 WHERE id=?', (b['id'],))
    return k


def tick(db, t):
    joint.expire(db,t)
    d = today(t)
    city.finish_bids(db,t)
    for last, in db.execute("SELECT DISTINCT tick FROM biz WHERE status='live' AND kind='fc' AND tick<?", (d,)).fetchall():
        start=datetime.fromisoformat(last).date()
        for i in range(1,min(14,(datetime.fromisoformat(d).date()-start).days)+1):
            city.league_day(db,(start+timedelta(days=i)).isoformat())
    for bid, in db.execute("SELECT id FROM biz WHERE status='live' AND (tick IS NULL OR tick<?)", (d,)).fetchall():
        b = row(db, bid)
        last = datetime.fromisoformat(b['tick'] or d).date()
        days = []
        while last < datetime.fromisoformat(d).date() and len(days) < 14:
            last += timedelta(days=1)
            days.append(last.isoformat())
        modern=economy.started(db,b['c'])
        for x in days:
            at=bank.midnight(x) if modern else t
            b = week_of(db, row(db, bid), at)
            if 'revenue' in KINDS[b['kind']]:
                coffee_day(db, b, x, at)
            else:
                fixed_day(db, b, x, at)
            if modern and b['kind']!='pawn':
                collect(db,b,at,auto=True)
        db.execute('UPDATE biz SET tick=? WHERE id=?', (days[-1] if days else d, bid))
        if modern:continue
        b = row(db, bid)
        if b['kind'] in ('book', 'slots') or ('revenue' in KINDS[b['kind']] and (b['manager'] or 'director' in services(db,bid))):
            collect(db, b, t, auto=True)
    overdue(db, t)
    weekly_post(db, t)
    gov.tick(db, t)


def weekly_post(db, t):
    """Monday: last week's result of every business, once per group."""
    w = bank.week(t)
    prev = w - 7 * 86400
    since, until = bank.day(prev), bank.day(w - 1)
    for c, in db.execute("SELECT DISTINCT c FROM biz WHERE status='live' AND opened<?", (w,)).fetchall():
        if not db.execute('INSERT OR IGNORE INTO biz_posted VALUES(?,?)', (c, prev)).rowcount:
            continue
        lines = []
        for b in live(db, c):
            if b['opened'] >= w:
                continue
            got, spent = db.execute("""SELECT coalesce(sum(CASE WHEN n>0 THEN n END),0),coalesce(sum(CASE WHEN n<0 THEN n END),0) FROM biz_log
                                       WHERE biz=? AND d BETWEEN ? AND ? AND kind IN ('day','earn','cost')""", (b['id'], since, until)).fetchone()
            if b['kind'] == 'pawn':
                got += bank.first(db, "SELECT coalesce(sum(owed-n),0) FROM pawn_loan WHERE biz=? AND status='paid' AND t BETWEEN ? AND ?", b['id'], prev, w)
            owners = ', '.join(f'{name_of(db, c, u)} {bp / unit(db,b["id"]):g}%' for u, bp in holders(db, b['id']).items())
            lines.append(f"{KINDS[b['kind']]['name']} ({owners}): {'+' if got + spent >= 0 else '−'}{money(abs(got + spent))}")
        if lines:
            post(db, c, '🏢 P28 Бизнес · итоги недели\n' + '\n'.join(lines))


def post(db, c, text):
    if db.execute("SELECT 1 FROM club_quiet WHERE chat=? AND game='business'", (c,)).fetchone():
        return
    db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'business',key,? FROM rooms WHERE chat=?", (text[:3800], c))


# ---------------------------------------------------------------- turnover income

def earn(db, b, n, t, label, retained=0):
    """Turnover income with the weekly ceiling. Returns rubles credited."""
    b = week_of(db, row(db, b['id']), t)
    modern=economy.started(db,b['c'])
    spec = spec_for(b['kind'],modern)
    # Госзаказ payments are in week_in for the weekly reports but do not use up the turnover ceiling.
    income = min(n * spec['rate'] // 10000, max(0, spec['cap'] - (b['week_in'] - b['week_gov'])))
    if modern:
        income=min(income,max(0,retained))
    if income > 0:
        db.execute('UPDATE biz SET kassa=kassa+?,week_in=week_in+?,total_in=total_in+? WHERE id=?', (income, income, income, b['id']))
        note(db, b, t, 'earn', income, label)
    return max(0, income)


def potential(game):
    """True when the finished casino round could at least double the stake."""
    mode, path = game.get('mode'), game.get('path') or []
    if mode in ('dice', 'slots', 'plinko'):
        return True
    if mode == 'mine':
        return len(path) >= 4
    if mode == 'flight':
        import casino
        return math.prod(casino.ROUTES[a][1] for a in path) >= 2 * 100 ** len(path)
    return False


def casino_round(db, c, u, game, t):
    """Called by the casino when a round ends."""
    try:
        shops = live(db, c, 'slots')
    except sqlite3.OperationalError:      # a database without the business tables
        return 0
    for b in shops:
        if u in holders(db, b['id']) or not potential(game) or not game.get('stake'):
            return 0
        return earn(db, b, game['stake'], t, f"Казино · {name_of(db, c, u)} · ставка {money(game['stake'])}", game["stake"]-game.get("pay",game["stake"]))
    return 0


def odds(k, legs):
    """Lowest combined price of any combination in the coupon, void legs at 1. None when every leg is void."""
    if legs and all(l.get('r') == 0 for l in legs):
        return None
    return min(math.prod(float(x['price']) if x.get('r') != 0 else 1.0 for x in combo) for combo in itertools.combinations(legs, k))


def slip_turnover(db, slip, opened, owners):
    """Rubles of turnover a settled coupon brings, or None to look again later."""
    sid, c, u, w, k, stake, raw, pay, done = slip
    if u in owners or done < opened or not stake or bank.first(db,'SELECT 1 FROM sp_part WHERE child=?',sid):
        return 0
    legs = json.loads(raw)
    best = odds(k, legs)
    if best is None or best < MIN_ODDS:
        return 0
    if len(legs) == 1:
        # One single per match counts: the biggest, and the first of equal ones.
        match = legs[0]['id']
        rivals = []
        for oid, os, opay, oraw in db.execute('SELECT id,stake,pay,legs FROM sp_slip WHERE c=? AND u=? AND w=? AND id<>?', (c, u, w, sid)):
            ol = json.loads(oraw)
            if len(ol) == 1 and ol[0]['id'] == match and not bank.first(db,'SELECT 1 FROM sp_part WHERE child=?',oid):
                if opay is None:
                    return None
                rivals.append((os, oid))
        if any(os > stake or (os == stake and oid < sid) for os, oid in rivals):
            return 0
    own = bank.first(db, 'SELECT own FROM fund12 WHERE id=?', sid) or 0
    own = min(own, stake)
    return own + (stake - own) * FREEBET // 100


def football(db, t):
    for b in db.execute("SELECT id,c,opened FROM biz WHERE kind='book' AND status='live'").fetchall():
        bid, c, opened = b
        owners = holders(db, bid)
        for slip in db.execute("""SELECT id,c,u,w,k,stake,legs,pay,done FROM sp_slip s WHERE c=? AND pay IS NOT NULL AND done>=?
                                  AND NOT EXISTS(SELECT 1 FROM biz_seen z WHERE z.slip=s.id) ORDER BY id""", (c, opened)).fetchall():
            n = slip_turnover(db, slip, opened, owners)
            if n is None:
                continue
            got = earn(db, dict(id=bid), n, t, f'Купон №{slip[0]} · {name_of(db, c, slip[2])} · в зачёт {money(n)}',slip[5]-slip[7]) if n else 0
            db.execute('INSERT OR IGNORE INTO biz_seen VALUES(?,?,?)', (slip[0], bid, got))


# ---------------------------------------------------------------- pawnshop

def stocks_value(db, c, u):
    try:
        return bank.portfolio(db, c, u)
    except Exception:
        return 0


def loans(db, c, u):
    cols = ('id', 'biz', 'n', 'owed', 'paid', 't', 'due', 'status')
    return [dict(zip(cols, r)) for r in db.execute(
        "SELECT id,biz,n,owed,paid,t,due,status FROM pawn_loan WHERE c=? AND u=? AND status IN ('live','overdue') ORDER BY id", (c, u))]


def debt(db, c, u):
    return sum(l['owed'] - l['paid'] for l in loans(db, c, u))


def limit(db, c, u):
    shop = (live(db, c, 'pawn') or [None])[0]
    if not shop or u in holders(db, shop['id']) or loans(db, c, u):
        return 0
    return max(0, min(LOAN_MAX, shop['kassa'], stocks_value(db, c, u) * LOAN_SHARE // 100))


def borrow(db, c, u, n, days, t):
    shop = (live(db, c, 'pawn') or [None])[0]
    need(shop, 'В клубе пока нет ломбарда')
    need(u not in holders(db, shop['id']), 'Владельцы не берут займы в своём ломбарде')
    need(not loans(db, c, u), 'Сначала верните текущий заём')
    need(days in (7, 14), 'Срок 7 или 14 дней')
    need(type(n) is int and 1_000 <= n <= limit(db, c, u), 'Можно взять до ' + money(limit(db, c, u)) + ': не больше 30 000 ₽, половины счёта на Бирже и кассы ломбарда')
    owed = n + n * LOAN_RATE * (days // 7) // 10000
    db.execute('UPDATE biz SET kassa=kassa-? WHERE id=?', (n, shop['id']))
    db.execute('INSERT INTO pawn_loan(biz,c,u,n,owed,t,due) VALUES(?,?,?,?,?,?,?)', (shop['id'], c, u, n, owed, t, t + days * 86400))
    bank.log(db, c, u, t, 'biz', n, n, f'Ломбард · заём на {days} дней, вернуть {money(owed)}')
    note(db, shop, t, 'loan', -n, f'Заём {name_of(db, c, u)} {money(n)} · вернёт {money(owed)}')
    return f'Заём выдан. Вернуть {money(owed)} до ' + datetime.fromtimestamp(t + days * 86400, MSK).strftime('%d.%m %H:%M')


def repay(db, c, u, lid, t, auto=False):
    l = db.execute("SELECT id,biz,n,owed,paid,status FROM pawn_loan WHERE id=? AND c=? AND u=? AND status IN ('live','overdue')", (lid, c, u)).fetchone()
    need(l, 'Заём уже закрыт')
    lid, bid, n, owed, paid, status = l
    left = owed - paid
    take = min(left, bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u))
    need(take > 0 or auto, 'В кошельке нет денег')
    if take:
        bank.log(db, c, u, t, 'biz', take, -take, 'Ломбард · возврат займа' + (' · по сроку' if auto else ''))
        db.execute('UPDATE pawn_loan SET paid=paid+? WHERE id=?', (take, lid))
        db.execute('UPDATE biz SET kassa=kassa+? WHERE id=?', (take, bid))
        note(db, dict(id=bid), t, 'repay', take, f'Возврат {name_of(db, c, u)} {money(take)}')
    if take == left:
        db.execute("UPDATE pawn_loan SET status='paid' WHERE id=?", (lid,))
        db.execute('UPDATE biz SET week_in=week_in+?,total_in=total_in+? WHERE id=?', (owed - n, owed - n, bid))
    return left - take


def seize(db, c, u, bid, left, t):
    """Forced sale of the borrower's exchange account at the latest price, up to what is owed."""
    import stocks
    target, got = left * 100, 0
    a = stocks.acct(db, c, u)
    cash = min(target, a['rub'] - a['rub_hold'])
    if cash > 0:
        db.execute('UPDATE inv_acct SET rub=rub-? WHERE c=? AND u=?', (cash, c, u))
        stocks.tx(db, c, u, t, 'withdraw', '', 0, 0, -cash, 0, 'RUB', 'Ломбард · взыскание долга')
        got += cash
    for code, p in sorted(stocks.positions(db, c, u).items(), key=lambda kv: -stocks.holding_value(kv[0], kv[1])):
        if got >= target:
            break
        for o in stocks.order_rows(db, "c=? AND u=? AND code=? AND status='open'", (c, u, code)):
            stocks.close(db, o, 'cancel', 'Бумаги проданы ломбардом')
        v = stocks.holding_value(code, p)
        db.execute('DELETE FROM inv_pos WHERE c=? AND u=? AND code=?', (c, u, code))
        stocks.tx(db, c, u, t, 'sell', code, p['q'], 0, v, 0, 'RUB', 'Ломбард · продажа в счёт долга')
        got += v
    if got > target:
        db.execute('UPDATE inv_acct SET rub=rub+? WHERE c=? AND u=?', (got - target, c, u))
        got = target
    rub = got // 100
    if rub:
        db.execute("UPDATE pawn_loan SET paid=paid+? WHERE c=? AND u=? AND biz=? AND status IN ('live','overdue')", (rub, c, u, bid))
        db.execute('UPDATE biz SET kassa=kassa+? WHERE id=?', (rub, bid))
        note(db, dict(id=bid), t, 'seize', rub, f'Взыскано с Биржи {name_of(db, c, u)} {money(rub)}')
    return rub


def overdue(db, t):
    for lid, bid, c, u, n, owed in db.execute("SELECT id,biz,c,u,n,owed FROM pawn_loan WHERE status IN ('live','overdue') AND due<=?", (t,)).fetchall():
        left = repay(db, c, u, lid, t, auto=True)
        if left > 0:
            left -= seize(db, c, u, bid, left, t)
        if left <= 0:
            db.execute("UPDATE pawn_loan SET status='paid' WHERE id=?", (lid,))
            db.execute('UPDATE biz SET week_in=week_in+?,total_in=total_in+? WHERE id=?', (owed - n, owed - n, bid))
        else:
            db.execute("UPDATE pawn_loan SET status='overdue' WHERE id=?", (lid,))


# ---------------------------------------------------------------- buying and selling

def found(db, c, kind, shares, t, discount=0):
    need(shares and all(type(bp) is int and 0 < bp <= SHARE_SCALE for bp in shares.values())
         and sum(shares.values()) in (10000, SHARE_SCALE), 'Сумма долей предприятия должна быть 100%')
    spec = KINDS[kind]
    kassa = spec['price'] - spec.get('license', spec['price']) if kind == 'pawn' else 0
    fee = spec['price'] - discount - kassa
    cur = db.execute('INSERT INTO biz(c,kind,invested,kassa,opened,tick,w) VALUES(?,?,?,?,?,?,?)',
                     (c, kind, fee, kassa, t, today(t), bank.week(t)))
    bid = cur.lastrowid
    table = 'biz_fine' if sum(shares.values()) == SHARE_SCALE else 'biz_share'
    for u, bp in shares.items():
        db.execute(f'INSERT INTO {table} VALUES(?,?,?)', (bid, u, bp))
    bank.to_fund(db, c, next(iter(shares)), t, 'biz', fee, spec['name'] + ' · покупка')
    note(db, dict(id=bid), t, 'open', 0, 'Открытие · ' + ', '.join(f'{name_of(db, c, u)} {bp / unit(db,bid):g}%' for u, bp in shares.items()))
    owners = ', '.join(name_of(db, c, u) + (f' ({bp / unit(db,bid):g}%)' if len(shares) > 1 else '') for u, bp in shares.items())
    post(db, c, f"🏢 {owners} {'открыли' if len(shares) > 1 else 'открыл(а)'}: {spec['name']} за {money(spec['price']-discount)}")
    return bid


def coffee_holder(db, c, u):
    return bank.first(db, "SELECT count(*) FROM biz_ownership s JOIN biz b ON b.id=s.biz WHERE b.c=? AND b.kind='coffee' AND b.status='live' AND s.u=?", c, u)


def pay(db, c, u, n, t, label):
    need(bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u) >= n, 'В кошельке не хватает ' + money(n))
    bank.log(db, c, u, t, 'biz', n, -n, label)


def buy(db, c, u, kind, t):
    need(kind in KINDS, 'Нет такого бизнеса')
    spec = KINDS[kind]
    if kind == 'fc':
        need(not any(u in holders(db,b['id']) for b in live(db,c,'fc')), 'У вас уже есть футбольный клуб')
    elif kind == 'coffee':
        need(not coffee_holder(db, c, u), 'У вас уже есть кофейня')
    else:
        need(not live(db, c, kind), spec['name'] + ' уже есть в клубе. Её можно купить у владельцев')
        need(not open_pool(db, c, kind), 'По этому бизнесу уже идёт складчина')
    pay(db, c, u, spec['price'], t, spec['name'] + ' · покупка')
    found(db, c, kind, {u: 10000}, t)
    return spec['name'] + ' теперь ваша'


def open_pool(db, c, kind):
    return bank.first(db, "SELECT id FROM biz_pool WHERE c=? AND kind=? AND status='open'", c, kind)


def pledges(db, pid):
    return dict(db.execute('SELECT u,n FROM biz_pledge WHERE pool=? ORDER BY t,rowid', (pid,)))


def pool_start(db, c, u, kind, n, t):
    need(kind in KINDS and kind not in ('coffee','fc'), 'Это предприятие покупают целиком')
    need(not live(db, c, kind), KINDS[kind]['name'] + ' уже есть в клубе')
    need(not open_pool(db, c, kind), 'Складчина уже открыта')
    pid = db.execute('INSERT INTO biz_pool(c,kind,starter,t) VALUES(?,?,?,?)', (c, kind, u, t)).lastrowid
    post(db, c, f"🤝 {name_of(db, c, u)} собирает складчину: {KINDS[kind]['name']} за {money(KINDS[kind]['price'])}. Присоединяйтесь в разделе «Бизнес»")
    return pledge(db, c, u, pid, n, t)


def pledge(db, c, u, pid, n, t):
    p = db.execute("SELECT kind FROM biz_pool WHERE id=? AND c=? AND status='open'", (pid, c)).fetchone()
    need(p, 'Складчина уже закрыта')
    kind = p[0]
    price = KINDS[kind]['price']
    have = pledges(db, pid)
    discount=price//10 if len(set(have)|{u})>=3 and economy.started(db,c) else 0
    target=price-discount
    left = price - sum(have.values())
    if sum(have.values()) < target and left!=price:
        left=target-sum(have.values())
    need(type(n) is int and n >= min(10_000, left), 'Взнос от 10 000 ₽')
    n = min(n, left)
    need((have.get(u,0)+n)*10000>=price,'Слишком маленькая доля · завершить сбор может текущий участник')
    pay(db, c, u, n, t, KINDS[kind]['name'] + ' · взнос в складчину')
    db.execute('INSERT INTO biz_pledge VALUES(?,?,?,?) ON CONFLICT(pool,u) DO UPDATE SET n=n+excluded.n', (pid, u, n, t))
    have = pledges(db, pid)
    paid=sum(have.values())
    if paid < target:
        return f'Взнос {money(n)} принят. Осталось собрать {money(target - paid)}'
    shares = {x: v * 10000 // paid for x, v in sorted(have.items(), key=lambda kv: -kv[1])}
    first_ = next(iter(shares))
    shares[first_] += 10000 - sum(shares.values())
    need(all(shares.values()),'Доля участника меньше 0,01%')
    db.execute("UPDATE biz_pool SET status='done' WHERE id=?", (pid,))
    if paid>target:
        # A third partner can join after 90% was already collected.
        for owner,refund in split(paid-target,shares).items():
            if refund:bank.log(db,c,owner,t,'biz',refund,refund,'Скидка за складчину')
    found(db, c, kind, shares, t, discount)
    return KINDS[kind]['name'] + ' куплена складчиной'


def unpledge(db, c, u, pid, t, reason='Возврат взноса'):
    n = bank.first(db, "SELECT n FROM biz_pledge l JOIN biz_pool p ON p.id=l.pool WHERE l.pool=? AND l.u=? AND p.c=? AND p.status='open'", pid, u, c)
    need(n, 'Взноса нет')
    kind = bank.first(db, 'SELECT kind FROM biz_pool WHERE id=?', pid)
    bank.log(db, c, u, t, 'biz', n, n, KINDS[kind]['name'] + ' · ' + reason.lower())
    db.execute('DELETE FROM biz_pledge WHERE pool=? AND u=?', (pid, u))
    if not pledges(db, pid):
        db.execute("UPDATE biz_pool SET status='cancel' WHERE id=?", (pid,))
    return 'Взнос возвращён'


def expire(db, t):
    for pid, c in db.execute("SELECT id,c FROM biz_pool WHERE status='open' AND t<?", (t - POOL_HOURS * 3600,)).fetchall():
        for u in list(pledges(db, pid)):
            unpledge(db, c, u, pid, t, 'Складчина не собрана за 3 дня')
        db.execute("UPDATE biz_pool SET status='cancel' WHERE id=?", (pid,))
    db.execute("UPDATE biz_offer SET status='expired' WHERE status='open' AND t<?", (t - OFFER_HOURS * 3600,))


def mine(db, c, u, bid):
    b = row(db, bid)
    need(b and b['c'] == c and b['status'] == 'live', 'Бизнес не найден')
    need(u in holders(db, bid), 'Это не ваш бизнес')
    return b


def needs_consent(db, c, bid):
    return len(holders(db,bid)) > 1 and (economy.started(db,c) or joint.holding(db,bid))


def upgrade(db, c, u, bid, t, *, approved=False):
    b = mine(db, c, u, bid)
    need('revenue' in KINDS[b['kind']], 'Недоступно')
    need(approved or (u==major(db,bid) and not needs_consent(db,c,bid)),
         'Нужно согласие совладельцев')
    need(b['level'] < len(LEVELS), 'Уже максимальный уровень')
    full = levels(b['kind'],economy.started(db,c))[b['level']][0]
    # Новогодняя распродажа: −30% until the season ends. A co-owner approval after the end pays the full price.
    cost = season.price(db, full, t)
    sale = ' · распродажа −30%' if cost < full else ''
    parts = split(cost, holders(db, bid))
    for x, n in parts.items():
        need(bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, x) >= n, f'У {name_of(db, c, x)} не хватает {money(n)} на свою долю')
    for x, n in parts.items():
        if n:
            bank.log(db, c, x, t, 'biz', n, -n, f"{KINDS[b['kind']]['name']} · улучшение до {b['level'] + 1} уровня" + sale)
    # The value of the firm grows by what was really paid, so a discounted upgrade cannot be resold at full price.
    db.execute('UPDATE biz SET level=level+1,invested=invested+? WHERE id=?', (cost, bid))
    bank.to_fund(db, c, u, t, 'biz', cost, KINDS[b['kind']]['name'] + ' · улучшение' + sale)
    note(db, b, t, 'upgrade', 0, f"Улучшение до {b['level'] + 1} уровня за {money(cost)}" + sale)
    season.invest(db, c, parts, t)
    return f"Предприятие {b['level'] + 1} уровня"


def manager(db, c, u, bid, t):
    need(not economy.started(db,c),'Касса перечисляется автоматически')
    b = mine(db, c, u, bid)
    need('revenue' in KINDS[b['kind']], 'Недоступно')
    need(u == major(db, bid), 'Решение за основным владельцем')
    need('director' not in services(db,bid),'Директор уже собирает кассу')
    db.execute('UPDATE biz SET manager=? WHERE id=?', (0 if b['manager'] else 1, bid))
    return 'Управляющий уволен' if b['manager'] else f'Управляющий нанят за {MANAGER}% выручки'


def sell(db, c, u, bid, t, *, approved=False):
    b = mine(db, c, u, bid)
    need(approved or (u==major(db,bid) and not needs_consent(db,c,bid)),
         'Нужно согласие совладельцев')
    need(not db.execute("SELECT 1 FROM pawn_loan WHERE biz=? AND status IN ('live','overdue')", (bid,)).fetchone(), 'Сначала должны вернуть все займы')
    need(not gov.busy(db, bid), 'Бизнес выполняет госзаказ. Продать клубу можно после последней выплаты')
    collect(db, b, t)
    b = row(db, bid)
    back = b['invested'] * (80 if economy.started(db,b['c']) else RESALE) // 100 + max(0, b['kassa'])
    for x, n in split(back, holders(db, bid)).items():
        if n:
            bank.log(db, c, x, t, 'biz', n, n, KINDS[b['kind']]['name'] + ' · продажа клубу')
    db.execute("UPDATE biz SET status='sold',kassa=0 WHERE id=?", (bid,))
    joint.ownership_changed(db,c,bid,t,holders(db,bid))
    db.execute("UPDATE biz_offer SET status='cancel' WHERE biz=? AND status='open'", (bid,))
    note(db, b, t, 'sold', back, 'Продано клубу за ' + money(back))
    post(db, c, f"🏢 {KINDS[b['kind']]['name']} продана клубу за {money(back)}")
    return 'Продано клубу за ' + money(back)


def offer(db, c, u, bid, buyer, pct, price, t):
    b = mine(db, c, u, bid)
    have = holders(db, bid)[u]
    need(type(pct) is int and 1 <= pct and pct * unit(db,bid) <= have, 'Можно продать до ' + str(have // unit(db,bid)) + '%')
    need(type(price) is int and 0 <= price <= 10**8, 'Проверь цену')
    need(buyer != u and bank.first(db, 'SELECT 1 FROM b11_user WHERE c=? AND u=?', c, buyer), 'Выберите игрока')
    db.execute('INSERT INTO biz_offer(biz,seller,buyer,bp,price,t) VALUES(?,?,?,?,?,?)', (bid, u, buyer, pct * unit(db,bid), price, t))
    return f'Предложение отправлено {name_of(db, c, buyer)}'


def answer(db, c, u, oid, yes, t, seen=None):
    o = db.execute("SELECT biz,seller,buyer,bp,price FROM biz_offer WHERE id=? AND status='open'", (oid,)).fetchone()
    need(o, 'Предложение уже закрыто')
    bid, seller, buyer, bp, price = o
    company = row(db,bid)
    need(company and company['c']==c and company['status']=='live','Предприятие недоступно')
    if yes:
        need(bank.first(db,'SELECT t FROM biz_offer WHERE id=?',oid)>=t-OFFER_HOURS*3600,'Предложение истекло')
    mode='sale'
    if buyer=='*' and yes:
        mode,price=quote22(db,oid,price,bank.first(db,'SELECT t FROM biz_offer WHERE id=?',oid),t)
        if mode=='auction':
            need(price==seen,'Цена аукциона изменилась. Обновите предложения')
        if mode=='ipo':
            need(holders(db,bid).get(seller)==scale(db,bid),'Состав владельцев изменился')
        need(u!=seller,'Нельзя купить собственную долю')
        buyer=u
    need(u in (seller, buyer), 'Это не ваше предложение')
    if not yes:
        db.execute("UPDATE biz_offer SET status=? WHERE id=?", ('cancel' if u == seller else 'declined', oid))
        return 'Предложение отменено' if u == seller else 'Вы отказались'
    need(u == buyer, 'Ждём ответа покупателя')
    b = row(db, bid)
    shares = holders(db, bid)
    total = scale(db,bid)
    table = "biz_fine" if total == SHARE_SCALE else "biz_share"
    need(sum(shares.values()) == total and 0 < bp <= total and seller != buyer,
         'Некорректное распределение долей')
    need(b['status'] == 'live' and shares.get(seller, 0) >= bp, 'У продавца уже нет этой доли')
    need(shares.get(buyer, 0) + bp <= total, 'Доля покупателя не может превышать 100%')
    need(b['kind'] != 'coffee' or buyer in holders(db, bid) or not coffee_holder(db, c, buyer), 'У вас уже есть кофейня')
    if b['kind']=='fc':
        need(not any(x['id']!=bid and buyer in holders(db,x['id']) for x in live(db,c,'fc')), 'У покупателя уже есть клуб')
    db.execute('DELETE FROM city_vote WHERE biz=?',(bid,))
    if price:
        pay(db, c, buyer, price, t, f"{KINDS[b['kind']]['name']} · покупка доли {bp // (total//100)}%")
        if mode=='ipo':
            db.execute('UPDATE biz SET kassa=kassa+? WHERE id=?',(price,bid))
            note(db,company,t,'ipo',price,'IPO · в кассу предприятия '+money(price))
        else:
            bank.log(db, c, seller, t, 'biz', price, price, f"{KINDS[b['kind']]['name']} · продажа доли {bp // (total//100)}%")
    if holders(db,bid)[seller]==bp:
        db.execute(f'DELETE FROM {table} WHERE biz=? AND u=?',(bid,seller))
    else:
        db.execute(f'UPDATE {table} SET bp=bp-? WHERE biz=? AND u=?', (bp, bid, seller))
    db.execute("UPDATE biz_offer SET status='cancel' WHERE biz=? AND id<>? AND status='open' AND id IN (SELECT offer FROM biz_market22 WHERE mode='ipo')",(bid,oid))
    db.execute(f'INSERT INTO {table} VALUES(?,?,?) ON CONFLICT(biz,u) DO UPDATE SET bp=bp+excluded.bp', (bid, buyer, bp))
    db.execute("UPDATE biz_offer SET status='done',buyer=?,price=? WHERE id=?", (buyer,price,oid))
    db.execute("UPDATE biz_offer SET status='cancel' WHERE biz=? AND seller=? AND status='open' AND bp>?",(bid,seller,holders(db,bid).get(seller,0)))
    joint.ownership_changed(db,c,bid,t,shares)
    note(db, b, t, 'share', price, f'{name_of(db, c, seller)} → {name_of(db, c, buyer)}: {bp // (total//100)}% за {money(price)}')
    post(db, c, f"🤝 {name_of(db, c, buyer)} купил(а) {bp // (total//100)}% · {KINDS[b['kind']]['name']} у {name_of(db, c, seller)} за {money(price)}")
    return f'Доля {bp // (total//100)}% теперь ваша'


# ---------------------------------------------------------------- capital

def worth(db, b):
    """Rubles a whole business is worth to its owners."""
    if b['kind'] == 'pawn':
        out = bank.first(db, "SELECT coalesce(sum(owed-paid),0) FROM pawn_loan WHERE biz=? AND status IN ('live','overdue')", b['id'])
        return b['invested'] * (80 if economy.started(db,b['c']) else RESALE) // 100 + b['kassa'] + out
    return b['invested'] * (80 if economy.started(db,b['c']) else RESALE) // 100 + b['kassa']


def capital(db, c, u):
    """(assets, debt) in rubles for the club's capital, ranking and wealth tax."""
    assets = 0
    for bid, bp in db.execute("SELECT s.biz,s.bp FROM biz_ownership s JOIN biz b ON b.id=s.biz WHERE b.c=? AND s.u=? AND b.status='live'", (c, u)).fetchall():
        assets += worth(db, row(db, bid)) * bp // scale(db,bid)
    pool = bank.first(db, "SELECT coalesce(sum(l.n),0) FROM biz_pledge l JOIN biz_pool p ON p.id=l.pool WHERE p.c=? AND l.u=? AND p.status='open'", c, u)
    import bazaar   # Ёлочный базар shares at the buyout value and open pledges
    return assets + pool + city.capital(db,c,u) + bazaar.capital(db,c,u), debt(db, c, u)


def safe_capital(db, c, u):
    try:
        return capital(db, c, u)
    except sqlite3.OperationalError:      # a database without the business tables
        return 0, 0


bank.business = safe_capital


# ---------------------------------------------------------------- view and API

def history(db, bid, days=30):
    since = (datetime.now(MSK).date() - timedelta(days=days - 1)).isoformat()
    per = dict(db.execute("SELECT d,sum(n) FROM biz_log WHERE biz=? AND d>=? AND kind IN ('day','earn','cost') GROUP BY d", (bid, since)))
    start = datetime.fromisoformat(since).date()
    return [[(start + timedelta(days=i)).isoformat(), per.get((start + timedelta(days=i)).isoformat(), 0)] for i in range(days)]


def card(db, b, u, t=None):
    t = int(time.time() if t is None else t)
    shares = holders(db, b['id'])
    modern=economy.started(db,b['c'])
    spec = spec_for(b['kind'],modern)
    out = dict(b, plan=city.plan(db,b['id'],b['kind']), name=spec['name'], owners=[dict(id=x, name=name_of(db, b['c'], x), pct=bp / unit(db,b["id"])) for x, bp in shares.items()],
               scale=scale(db,b["id"]), mine=shares.get(u, 0) / unit(db,b["id"]), canManage=u in shares, jointId=joint.holding(db,b['id']), major=next(iter(shares), None) == u, worth=worth(db, b), cap=spec.get('cap'),
               log=[dict(t=t, n=n, label=l) for t, n, l in db.execute('SELECT t,n,label FROM biz_log WHERE biz=? ORDER BY id DESC LIMIT 40', (b['id'],))],
               chart=history(db, b['id']))
    if 'revenue' in spec:
        out['services'] = services(db,b['id'])
        lv = LEVELS[b['level'] - 1]
        out.update(revenue=[x * lv[1] // 100 for x in spec['revenue']], cost=spec['cost'] * lv[2] // 100,
                   next=levels(b['kind'],modern)[b['level']] if b['level'] < len(LEVELS) else None)
        # Новогодняя распродажа: the price the player pays (and the server charges) is in next[0] and branchCost;
        # the full price stays in nextFull and branchFull for the crossed-out label.
        branch = KINDS[b['kind']]['price'] // 3
        out.update(branchFull=branch, branchCost=season.price(db, branch, t), boost=season.boost_pct(db, b, t, shares))
        if out['next']:
            out['nextFull'] = out['next'][0]
            out['next'] = [season.price(db, out['next'][0], t), *out['next'][1:]]
        if season.sale_on(db, t):
            out['sale'] = dict(pct=season.SALE, ends=season.END)
    if b['kind'] == 'pawn':
        out['loans'] = [dict(id=i, name=name_of(db, b['c'], x), n=n, owed=o, paid=p, due=d, status=s) for i, x, n, o, p, d, s in db.execute(
            "SELECT id,u,n,owed,paid,due,status FROM pawn_loan WHERE biz=? AND status IN ('live','overdue') ORDER BY due", (b['id'],))]
    return out


def view(db, c, u, t, note_=''):
    all_ = live(db, c)
    catalog = []
    modern=bool(economy.started(db,c))
    for kind in KINDS:
        spec=spec_for(kind,modern)
        owned = [b for b in all_ if b['kind'] == kind]
        pid = open_pool(db, c, kind)
        catalog.append(dict(weeklyNet=spec.get('weeklyNet'),revenue=spec.get('revenue'),kind=kind, name=spec['name'], price=spec['price'], about=spec['about'], rate=spec.get('rate'), cap=spec.get('cap'),
                            zone=city.DEFAULT[kind], taken=(any(u in holders(db,x['id']) for x in owned) if kind=='fc' else kind != 'coffee' and bool(owned)), count=len(owned),
                            pool=dict(id=pid, t=bank.first(db, 'SELECT t FROM biz_pool WHERE id=?', pid),
                                      people=[dict(id=x, name=name_of(db, c, x), n=n) for x, n in pledges(db, pid).items()]) if pid else None))
    people = [dict(id=x, name=n) for x, n in db.execute('SELECT u,n FROM b11_user WHERE c=? AND u<>? ORDER BY n', (c, u))]
    offers = [dict(id=i, biz=b, kind=row(db, b)['kind'], seller=name_of(db, c, s), buyer=name_of(db, c, x), out=s == u, pct=bp / unit(db,b), price=p, t=tt)
              for i, b, s, x, bp, p, tt in db.execute("SELECT id,biz,seller,buyer,bp,price,t FROM biz_offer WHERE status='open' AND buyer<>'*' AND (seller=? OR buyer=?) AND biz IN (SELECT id FROM biz WHERE c=?)", (u, u, c))]
    assets, owe = capital(db, c, u)
    mine_cards=[card(db,b,u,t) for b in all_ if u in holders(db,b['id'])]
    return dict(expansion=expansion.info(db,c,u,t),corp=corp.info(db,c,u,t),board=board.info(db,c,u,t),city=city.info(db,c,u,t,mine_cards),gov=gov.info(db,c,u,t),note=note_, now=t, wallet=bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u), me=u,
                listings=listings(db,c,u,t),catalog=catalog, mine=mine_cards,
                club=[dict(id=b['id'], plan=city.plan(db,b['id'],b['kind']), kind=b['kind'], name=KINDS[b['kind']]['name'], level=b['level'], week_in=b['week_in'],
                           owners=[dict(name=name_of(db, c, x), pct=bp / unit(db,b["id"])) for x, bp in holders(db, b['id']).items()]) for b in all_],
                people=people, offers=offers, assets=assets, pledged=bank.first(db, "SELECT coalesce(sum(l.n),0) FROM biz_pledge l JOIN biz_pool p ON p.id=l.pool WHERE p.c=? AND l.u=? AND p.status='open'", c, u), debt=owe, loans=loans(db, c, u), limit=limit(db, c, u),
                stocks=stocks_value(db, c, u), rules=dict(sale=dict(pct=season.SALE, ends=season.END) if season.sale_on(db, t) else None,modern=modern,levels=LEVELS if not modern else [], resale=80 if modern else RESALE, kassa_days=0 if modern else KASSA_DAYS, manager=0 if modern else MANAGER, min_odds=MIN_ODDS,
                                                          freebet=0 if modern else FREEBET, loan_max=LOAN_MAX, loan_rate=LOAN_RATE, loan_share=LOAN_SHARE, pool_hours=POOL_HOURS))


def merge22(db,c,u,target,source,t):
    need(type(target) is int and type(source) is int and source!=target,'Выберите два предприятия')
    dst,src=[mine(db,c,u,i) for i in (target,source)]
    need(not gov.busy(db,source),'Бизнес выполняет госзаказ. Присоединить его можно после последней выплаты')
    for b in (dst,src):
        need('revenue' in KINDS[b['kind']] and holders(db,b['id'])=={u:scale(db,b['id'])},'Нужны два полностью собственных производственных предприятия')
        need(b['kassa']>=0,'Сначала погасите дефицит кассы')
        need(not bank.first(db,"SELECT count(*) FROM biz_offer WHERE biz=? AND status='open' AND t>=?",b['id'],t-OFFER_HOURS*3600),'Сначала закройте предложения')
    need(dst['level']<len(LEVELS),'Уже максимальный уровень')
    need(src['invested']>=levels(dst['kind'],economy.started(db,c))[dst['level']][0],'Вложений второго предприятия не хватит на следующий уровень')
    db.execute('UPDATE biz SET level=level+1,invested=invested+?,kassa=kassa+? WHERE id=?',(src['invested'],src['kassa'],target))
    db.execute("UPDATE biz SET status='merged',kassa=0 WHERE id=?",(source,))
    joint.ownership_changed(db,c,source,t,[u])
    note(db,dst,t,'merge',0,f"Присоединено предприятие №{source} · уровень +1")
    return 'Слияние завершено'


def recover22(db,c,u,bid,t,close=False):
    b=mine(db,c,u,bid)
    need('revenue' in KINDS[b['kind']] and b['kassa']<0,'Нет дефицита кассы')
    if close:
        need(holders(db,bid)=={u:scale(db,bid)} and worth(db,b)<=0,'Банкротство доступно единственному владельцу при неположительной оценке')
        need(not gov.busy(db,bid),'Бизнес выполняет госзаказ')
        db.execute("UPDATE biz SET status='bankrupt',kassa=0 WHERE id=?",(bid,))
        db.execute("UPDATE biz_offer SET status='cancel' WHERE biz=? AND status='open'",(bid,))
        joint.ownership_changed(db,c,bid,t,[u])
        note(db,b,t,'close',0,'Банкротство без выплаты')
        return 'Компания закрыта без выплаты'
    n=(-b['kassa']+3)//4
    pay(db,c,u,n,t,'Оздоровление предприятия')
    db.execute('UPDATE biz SET kassa=kassa+?,idle=0 WHERE id=?',(n,bid))
    note(db,b,t,'recover',n,'Взнос владельца · возобновление работы')
    return 'Внесено '+money(n)+' · работа возобновлена'


def company_decision(db,c,u,b,t,*,approved):
    # 'approved' is internal. It cannot be supplied in the client payload.
    op=b['op']
    if op=='sell':return sell(db,c,u,b.get('id'),t,approved=approved)
    if op=='upgrade':return upgrade(db,c,u,b.get('id'),t,approved=approved)
    if op=='supply':return city.action(db,c,u,b,t)
    if op=='service':
        bid,kind,on=b.get('id'),b.get('kind'),b.get('on')
        company=mine(db,c,u,bid)
        need('revenue' in KINDS[company['kind']] and (approved or major(db,bid)==u),'Только для владельца')
        need(kind!='director' or not economy.started(db,c),'Автосбор уже включён')
        need(isinstance(kind,str) and kind in SERVICES and type(on) is bool,'Выбери услугу')
        db.execute('INSERT OR IGNORE INTO biz_service VALUES(?,?)' if on else 'DELETE FROM biz_service WHERE biz=? AND kind=?',(bid,kind))
        if kind=='director' and on:
            db.execute('UPDATE biz SET manager=0 WHERE id=?',(bid,))
        msg=SERVICES[kind][0]+(' · подключено' if on else ' · отключено')
        note(db,company,t,'service',0,msg)
        return msg
    raise ValueError('Неизвестное решение')


def act(db, c, u, b, t):
    op = b.get('op', 'view')
    msg = ''
    tick(db, t)
    nonce = b.get('requestId')
    if op!='view' and nonce is not None:
        need(isinstance(nonce,str) and 12<=len(nonce)<=80,'Обновите страницу')
        if not db.execute('INSERT OR IGNORE INTO city_action VALUES(?,?,?,?)',(c,u,nonce,t)).rowcount:
            return view(db,c,u,t,'Уже обработано')
    if op in expansion.ACTIONS:
        need(nonce is not None,"Обновите страницу")
        msg=expansion.action(db,c,u,b,t)
    elif op in corp.ACTIONS or op in board.ACTIONS:
        need(nonce is not None,'Обновите страницу')
        msg=(corp if op in corp.ACTIONS else board).action(db,c,u,b,t)
    elif op in joint.ACTIONS:
        need(nonce is not None,'Обновите страницу')
        msg=joint.action(db,c,u,b,t)
    elif op in gov.ACTIONS:
        need(nonce is not None,'Обновите страницу')
        msg=gov.action(db,c,u,b,t)
    elif op in joint.DECISIONS:
        bid=b.get('id')
        need(type(bid) is int,'Выберите предприятие')
        company=mine(db,c,u,bid)
        if op=='upgrade' and 'level' in b:
            need(type(b['level']) is int and b['level']==company['level'],'Уровень уже изменился. Обновите страницу')
        if 'myBp' in b:
            need(type(b['myBp']) is int and b['myBp']==holders(db,bid)[u],'Ваша доля изменилась. Обновите страницу')
        if needs_consent(db,c,bid) or (nonce is not None and len(holders(db,bid))>1):
            need(nonce is not None,'Обновите страницу')
            msg=joint.propose(db,c,u,b,t)
        else:
            if op=='supply':need(nonce is not None,'Обновите страницу')
            msg=company_decision(db,c,u,b,t,approved=False)
    elif op in ('group','deposit','withdraw','sponsor','bid','vote','branch','configure','train','broadcast','team'):
        need(nonce is not None,'Обновите страницу')
        msg=city.action(db,c,u,b,t)
    elif op == 'merge':
        msg=merge22(db,c,u,b.get('id'),b.get('source'),t)
    elif op in ('recover','bankrupt'):
        msg=recover22(db,c,u,b.get('id'),t,op=='bankrupt')
    elif op == 'publish':
        msg = publish_share(db,c,u,b,t)
    elif op == 'buy':
        msg = buy(db, c, u, b.get('kind'), t)
    elif op == 'pool':
        msg = pool_start(db, c, u, b.get('kind'), b.get('n'), t)
    elif op == 'pledge':
        msg = pledge(db, c, u, b.get('pool'), b.get('n'), t)
    elif op == 'unpledge':
        msg = unpledge(db, c, u, b.get('pool'), t)
    elif op == 'collect':
        k = collect(db, mine(db, c, u, b.get('id')), t)
        msg = 'Выплачено ' + money(k) if k > 0 else 'Касса пуста' if not k else 'Расходы покрыты из кошелька'
    elif op == 'manager':
        msg = manager(db, c, u, b.get('id'), t)
    elif op == 'offer':
        msg = offer(db, c, u, b.get('id'), str(b.get('to')), b.get('pct'), b.get('price'), t)
    elif op in ('accept', 'decline'):
        msg = answer(db, c, u, b.get('offer'), op == 'accept', t, b.get('price'))
    elif op == 'borrow':
        msg = borrow(db, c, u, b.get('n'), b.get('days'), t)
    elif op == 'repay':
        left = repay(db, c, u, b.get('loan'), t)
        msg = 'Заём закрыт' if left <= 0 else 'Внесено, осталось ' + money(left)
    elif op != 'view':
        need(False, 'Неизвестное действие')
    return view(db, c, u, t, msg)


def step(connect, t=None):
    t = t or int(time.time())
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        expire(db, t)
        tick(db, t)
        football(db, t)


def worker(connect):
    while True:
        try:
            step(connect)
        except Exception as e:
            print('Business', type(e).__name__, e, flush=True)
        time.sleep(STEP_SECONDS)


def install(app, connect, auth):
    import asyncio
    from aiohttp import web

    def run(b):
        key, u, n, _ = auth(b['auth'])
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            r = db.execute('SELECT chat FROM rooms WHERE key=?', (key,)).fetchone()
            need(r, 'Откройте /business из группы')
            bank.ensure(db, r[0], u, n)
            t=int(time.time())
            if economy.started(db,r[0]):bank.daily(db,r[0],u,t)
            bank.collect_user(db, r[0], u, t)   # Overdue debts are taken from the wallet before any new spending.
            return act(db, r[0], u, b, t)

    async def api(request):
        try:
            b = await request.json()
            need(isinstance(b, dict) and isinstance(b.get('auth'), str), 'Откройте /business из группы')
            return web.json_response(await asyncio.to_thread(run, b), headers={'Cache-Control': 'no-store'},
                                     dumps=lambda x: json.dumps(x, ensure_ascii=False))
        except (ValueError, TypeError, KeyError) as e:
            return web.json_response(dict(error=str(e) if isinstance(e, ValueError) else 'Откройте раздел заново'), status=400)

    app.router.add_post('/business-api', api)


def command(db, c):
    lines = [f"{KINDS[b['kind']]['name']}: " + ', '.join(f"{name_of(db, c, x)} {bp / unit(db,b['id']):g}%" for x, bp in holders(db, b['id']).items()) for b in live(db, c)]
    return '🏙 Бизнес · ' + ('; '.join(lines)[:3500] if lines else '26 видов предприятий, холдинги и торги')

