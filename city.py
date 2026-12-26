"""Club city. All writes run inside the business worker/API's IMMEDIATE transaction."""
from datetime import date, datetime, timedelta

import bank
import joint
from bank import need, first

DAY = 86400
ZONES = ['Спальный', 'Центр', 'Деловой', 'Промзона', 'Развлечения', 'Набережная', 'Спортивный']
# Locations affect traffic and fixed costs separately.
LOCATION = [(97, 90), (114, 125), (105, 107), (93, 82), (108, 116), (112, 121), (103, 105)]
PRICES = {'low': ('Эконом', 87, 118), 'normal': ('Стандарт', 100, 100), 'high': ('Премиум', 120, 80)}
NEW = [
    ('kiosk', 'Киоск', 15000, 380, 750, 220, 0),
    ('flowers', 'Цветочная лавка', 35000, 840, 1430, 530, 1),
    ('farm', 'Ферма', 55000, 1250, 2310, 780, 3),
    ('wash', 'Автомойка', 100000, 2450, 4450, 1510, 0),
    ('pizza', 'Пиццерия', 150000, 3900, 6500, 2500, 1),
    ('gas', 'АЗС', 200000, 5500, 8500, 3500, 3),
    ('depot', 'Склад', 220000, 5450, 8100, 3180, 3),
    ('bar', 'Спортбар', 245000, 5900, 9500, 4000, 6),
    ('club', 'Ночной клуб', 300000, 6100, 15500, 7500, 4),
    ('food', 'Пищевой комбинат', 400000, 8750, 15200, 5800, 3),
    ('super', 'Супермаркет', 500000, 10200, 18600, 6800, 0),
    ('build', 'Строительная компания', 750000, 13600, 30200, 10900, 2),
    ('hotel', 'Отель', 1000000, 18800, 38200, 15600, 5),
    ('plant', 'Завод', 1500000, 30700, 53600, 24100, 3),
    ('mall', 'Торговый центр', 3000000, 60000, 96000, 48700, 1),
    ('fc', 'Футбольный клуб', 5000000, 70000, 168000, 80500, 6),
    ('air', 'Авиакомпания', 10000000, 139000, 380000, 185000, 2),
    ('oil', 'Нефтяная компания', 25000000, 310000, 850000, 395000, 3),
]
DEFAULT = dict(coffee=1, book=6, slots=4, pawn=2, office=2, store=0, factory=3, taxi=1)
EXTRA = {}
for key, title, price, low, high, cost, zone in NEW:
    DEFAULT[key] = zone
    EXTRA[key] = dict(name=title, price=price, revenue=(low, high), cost=cost,
                      about=f'{ZONES[zone]} · выручка {low:,}–{high:,} ₽, расходы {cost:,} ₽/день'.replace(',', ' '))
EVENTS = [
    ('Похолодание', ['coffee', 'pizza', 'gas'], 24),
    ('Городской фестиваль', ['flowers', 'kiosk', 'club', 'taxi'], 19),
    ('Ремонт магистрали', ['wash', 'gas', 'taxi'], -12),
    ('Матч звёзд', ['bar', 'fc', 'hotel'], 25),
    ('Сезон отпусков', ['hotel', 'air', 'store', 'mall'], 16),
    ('Сбор урожая', ['farm', 'food', 'super', 'depot'], 18),
    ('Деловой форум', ['office', 'build', 'plant', 'factory'], 22),
    ('Падение спроса на нефть', ['oil', 'gas'], -16),
    ('Выставка технологий', ['oil', 'factory', 'plant', 'build'], 14),
]
SUPPLY = {'farm': ['food', 'pizza', 'coffee'], 'food': ['depot', 'bar', 'super'],
          'depot': ['store', 'super', 'pizza', 'kiosk', 'coffee'], 'oil': ['gas'],
          'gas': ['taxi', 'air'], 'plant': ['factory', 'build'], 'build': ['mall', 'office', 'hotel'],
          'taxi': ['hotel', 'club', 'bar'], 'fc': ['bar']}
LANDMARKS = ['Центральный стадион', 'Аэропорт', 'Башня Сити', 'Порт', 'Гранд-отель']
STAFF = {'security': ('Охранник', 125), 'lawyer': ('Юрист', 200), 'finance': ('Финдиректор', 600),
         'director': ('Директор', 900)}
ROLES = ['Академия', 'Тренерский штаб', 'Стадион', 'Нападающий', 'Защитник']
MAX_ASK = 50_000
MANAGE = 2500        # basis points: district, brand, supplier price and the football squad need a 25% share


def schema(db):
    joint.schema(db)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS city_branch(biz INTEGER,zone INTEGER,cost INTEGER,PRIMARY KEY(biz,zone));
    CREATE TABLE IF NOT EXISTS city_plan(biz INTEGER PRIMARY KEY,brand TEXT,zone INTEGER,tariff TEXT,
      quality INTEGER DEFAULT 0, supplier_price INTEGER DEFAULT 0, broadcast INTEGER, broadcast_day TEXT);
    CREATE TABLE IF NOT EXISTS city_day(biz INTEGER,d TEXT,sales INTEGER,base INTEGER,wages INTEGER,
      manager INTEGER,traffic INTEGER,impact INTEGER,PRIMARY KEY(biz,d));
    CREATE TABLE IF NOT EXISTS city_contract(buyer INTEGER,seller INTEGER,amount INTEGER,t INTEGER,
      expires TEXT,PRIMARY KEY(buyer,t));
    CREATE TABLE IF NOT EXISTS city_group(c INTEGER,u TEXT,name TEXT,badge TEXT,balance INTEGER DEFAULT 0
      CHECK(balance>=0),sponsor INTEGER DEFAULT 0, PRIMARY KEY(c,u));
    CREATE TABLE IF NOT EXISTS city_bid(c INTEGER,w INTEGER,u TEXT,n INTEGER,closed INTEGER DEFAULT 0,PRIMARY KEY(c,w));
    CREATE TABLE IF NOT EXISTS city_vote(biz INTEGER,u TEXT,choice TEXT,PRIMARY KEY(biz,u));
    CREATE TABLE IF NOT EXISTS city_team(biz INTEGER,role INTEGER,lvl INTEGER CHECK(lvl BETWEEN 0 AND 5),PRIMARY KEY(biz,role));
    CREATE TABLE IF NOT EXISTS city_game(c INTEGER,d TEXT,a INTEGER,b INTEGER,x INTEGER,y INTEGER,PRIMARY KEY(c,d,a));
    CREATE INDEX IF NOT EXISTS city_games ON city_game(d,c);
    CREATE TABLE IF NOT EXISTS city_action(c INTEGER,u TEXT,nonce TEXT,t INTEGER,PRIMARY KEY(c,u,nonce));
    CREATE INDEX IF NOT EXISTS city_action_t ON city_action(t);
    """)


def event(c, d):
    label, kinds, change = EVENTS[(date.fromisoformat(d).toordinal() + c) % len(EVENTS)]
    return dict(day=d, label=label, kinds=kinds, change=change)


def plan(db, bid, kind):
    row = db.execute('SELECT brand,zone,tariff,quality,supplier_price,broadcast,broadcast_day FROM city_plan WHERE biz=?', (bid,)).fetchone()
    return dict(zip(('brand','zone','tariff','quality','ask','broadcast','day'), row or ('', DEFAULT[kind], 'normal', 0, 0, None, None)))


def team(db, bid):
    levels = dict(db.execute('SELECT role,lvl FROM city_team WHERE biz=?', (bid,)))
    return [levels.get(i, 0) for i in range(len(ROLES))]


def league_day(db, d):
    """One fixture per club per Moscow day. The saved schedule survives restarts."""
    from secrets import randbelow
    teams = {}
    for c, bid in db.execute("SELECT c,id FROM biz WHERE kind='fc' AND status='live' AND tick<? ORDER BY id", (d,)):
        teams.setdefault(c, []).append(bid)
    for c, ids in teams.items():
        if first(db, 'SELECT 1 FROM city_game WHERE c=? AND d=?', c, d):
            continue
        if len(ids) % 2:
            ids.append(0)
        n = date.fromisoformat(d).toordinal() % (len(ids)-1)
        order = ids[:1] + ids[1+n:] + ids[1:1+n]
        def goals(a, b):
            youth, coach, _, attack, _ = team(db,a)
            chance = 28 + youth + coach + attack*2 - 2*team(db,b)[4]
            return sum(randbelow(100) < chance for _ in range(5))
        for a,b in zip(order[:len(ids)//2], reversed(order)):
            if not a:
                a,b = b,a
            db.execute('INSERT INTO city_game VALUES(?,?,?,?,?,?)', (c,d,a,b,goals(a,b),goals(b,a)))


def fixtures(db, c, t):
    rows = db.execute("SELECT d,a,b,x,y FROM city_game WHERE c=? AND d>=? ORDER BY d DESC,a", (c, bank.day(t-27*DAY)))
    points, games = {}, []
    for d,a,b,x,y in rows:
        for i,v in ((a,x-y),(b,y-x)):
            if i:
                points[i] = points.get(i,0) + (3 if v>0 else 1 if not v else 0)
        if len(games)<20:
            games.append([d,a,b,x,y])
    return dict(games=games, ranking=sorted(points.items(),key=lambda x:-x[1]))


def supply(db, bid, d):
    """The current delivery of a live supplier. A sold, merged or bankrupt supplier delivers nothing,
    and a supplier sharing an owner with the buyer is a delivery to oneself and gives no demand."""
    for seller, amount, expires in db.execute("""SELECT d.seller,d.amount,d.expires FROM city_contract d JOIN biz s ON s.id=d.seller
            WHERE d.buyer=? AND d.expires>=? AND s.status='live' ORDER BY d.t DESC""", (bid, d)).fetchall():
        if not shared(db, bid, seller):
            return seller, amount, expires
    return None


def shared(db, a, b):
    """True when two firms have at least one owner in common."""
    return bool(first(db, 'SELECT 1 FROM biz_ownership x JOIN biz_ownership y ON x.u=y.u WHERE x.biz=? AND y.biz=?', a, b))


def min_ask(kind):
    """A week of deliveries costs at least one day of the supplier's own running costs (at most MAX_ASK)."""
    from business import KINDS
    return min(MAX_ASK, KINDS[kind]['cost'])


def supplier(db, c, bid, kind, seller, n):
    """Check a delivery offer for firm bid before it is proposed and again when it is signed."""
    from business import row
    src = row(db, seller) if type(seller) is int else None
    need(src and src['c']==c and src['status']=='live' and kind in SUPPLY.get(src['kind'],[]), 'Поставщик недоступен')
    need(not shared(db, bid, seller), 'Поставка самому себе недоступна')
    ask = plan(db, seller, src['kind'])['ask']
    need(type(n) is int and n>0 and n==ask, 'Поставщик сменил цену')
    need(ask>=min_ask(src['kind']), f"Цена поставщика ниже минимальной {min_ask(src['kind']):,} ₽".replace(',', ' '))
    return src


def manages(shares, u):
    """District, brand, supplier price and squad changes: at least a 25% share, or the largest holder."""
    return u in shares and (shares[u] * 10000 >= MANAGE * sum(shares.values()) or next(iter(shares), None) == u)


def effect(db, b, d, plans):
    """Traffic, cost and revenue multipliers. Existing firms keep the legacy tariff until configured."""
    from business import major
    c, bid, kind = b['c'], b['id'], b['kind']
    p = plan(db,bid,kind)
    active = kind in EXTRA or first(db,'SELECT 1 FROM city_plan WHERE biz=?',bid)
    traffic, rent = LOCATION[p['zone']] if active else (100,100)
    _, price, visitors = PRICES[p['tariff']]
    demand = event(c,d)
    if active and kind in demand['kinds']:
        traffic += demand['change']
    if active:
        rivals = first(db, """SELECT count(*) FROM biz b LEFT JOIN city_plan p ON p.biz=b.id
            WHERE b.c=? AND b.id<>? AND b.status='live' AND coalesce(p.zone,?)=?
            AND (b.kind=? OR p.zone IS NOT NULL) AND coalesce(p.tariff,'normal') IN ('normal','low')""",
            c,bid,DEFAULT[kind],p['zone'],kind)
        traffic += round((reputation(db,bid,p['quality'])-4)*5) + p['quality']*2 - min(15, rivals * (5 if price>100 else 3))
        if p['quality']>=2 and price>100:
            visitors+=9
    elif kind=='coffee':
        rivals=first(db,"SELECT count(*) FROM biz WHERE c=? AND status='live' AND kind='coffee'",c)
        traffic-=min(15,3*max(0,rivals-1))
    if supply(db,bid,d):
        traffic += 14
    if kind=='bar' and p['day']==d and p['broadcast']:
        traffic += 20
    if kind=='fc':
        game=db.execute('SELECT a,x,y FROM city_game WHERE c=? AND d=? AND (a=? OR b=?)',(c,d,bid,bid)).fetchone()
        if game:
            a,x,y=game
            diff=(x-y)*(1 if a==bid else -1)
            traffic+=20 if diff>0 else -8 if diff<0 else 0
        traffic+=team(db,bid)[2]*4
    owner = major(db,bid)
    if (first(db,'SELECT 1 FROM city_group WHERE c=? AND u=? AND sponsor>=?',c,owner,d)
        or first(db,'''SELECT 1 FROM joint38 g JOIN joint_firm38 f ON f.h=g.id
                        WHERE g.c=? AND f.biz=? AND g.sponsor>=?''',c,bid,d)):
        traffic+=6
    if first(db,'SELECT 1 FROM city_bid WHERE c=? AND u=? AND closed=1 AND w>=? AND w<?',c,owner,
             int(datetime.fromisoformat(d).replace(tzinfo=bank.MSK).timestamp())-10*DAY,
             int(datetime.fromisoformat(d).replace(tzinfo=bank.MSK).timestamp())-3*DAY):
        traffic+=8
    branches=branch_zones(db,bid)
    if branches:
        traffic+=sum(LOCATION[z][0]//4 for z in branches)
        rent+=sum(LOCATION[z][1]//5 for z in branches)
    if 'finance' in plans:
        rent=rent*92//100
    traffic=max(60,traffic)*visitors//100
    return traffic, price, rent


def branch_zones(db,bid):
    return [z for z, in db.execute('SELECT zone FROM city_branch WHERE biz=? ORDER BY zone',(bid,))]


def reputation(db,bid,quality):
    # Rating out of five: 4.0 baseline, up to 0.6 from training and 0.4 from reliable service.
    rows=list(db.execute('SELECT sales FROM city_day WHERE biz=? ORDER BY d DESC LIMIT 7',(bid,)))
    return round(min(5,4+quality*.2+sum(.06 if n else -.22 for n, in rows)),1)


def record(db,b,d,revenue,cost,wages,fee,impact):
    customers = revenue // max(1, b['invested']//400) if revenue else 0
    db.execute('INSERT OR IGNORE INTO city_day VALUES(?,?,?,?,?,?,?,?)',
               (b['id'],d,revenue,cost,wages,fee,customers,impact))


def bid_info(db,c,u,t):
    w = bank.week(t)
    row=db.execute('SELECT u,n FROM city_bid WHERE c=? AND w=?',(c,w)).fetchone()
    return dict(w=w, title=LANDMARKS[(w//(7*DAY))%len(LANDMARKS)], end=w+3*DAY,
                price=row[1] if row else 0, mine=bool(row and row[0]==u), leader=row[0] if row else None)


def finish_bids(db,t):
    for c,w,u,n in db.execute('SELECT c,w,u,n FROM city_bid WHERE closed=0 AND w<=?',(t-3*DAY,)).fetchall():
        if db.execute('UPDATE city_bid SET closed=1 WHERE c=? AND w=? AND closed=0',(c,w)).rowcount:
            bank.to_fund(db,c,u,t,'biz',n,'Аукцион · право управления на 7 дней')
    db.execute('DELETE FROM city_action WHERE t<?',(t-30*DAY,))


def capital(db,c,u):
    return joint.reserve(db,c,u) + first(db,'SELECT balance FROM city_group WHERE c=? AND u=?',c,u) + first(db,
        'SELECT coalesce(sum(n),0) FROM city_bid WHERE c=? AND u=? AND closed=0',c,u)


def brand(s):
    need(isinstance(s,str) and 1<=len(s.strip())<=30 and s.isprintable(), 'Название от 1 до 30 символов')
    return s.strip()


def controlled(db,c,u):
    from business import live,major
    return [b for b in live(db,c) if major(db,b['id'])==u and not joint.holding(db,b['id'])]


def action(db,c,u,q,t):
    import business as biz
    op, n, bid = q['op'], q.get('n'), q.get('id')
    if op=='group':
        need(len(controlled(db,c,u))>=2, 'Нужны два предприятия под вашим управлением')
        badge=q.get('badge')
        need(badge in ['◆','▲','✦','◉','⬢'], 'Выберите эмблему')
        db.execute("""INSERT INTO city_group(c,u,name,badge) VALUES(?,?,?,?)
            ON CONFLICT(c,u) DO UPDATE SET name=excluded.name,badge=excluded.badge""",(c,u,brand(q.get('name')),badge))
        return 'Холдинг сохранён'
    if op in ('deposit','withdraw','sponsor'):
        g=db.execute('SELECT balance,sponsor FROM city_group WHERE c=? AND u=?',(c,u)).fetchone()
        need(g,'Сначала создайте холдинг')
        if op=='sponsor':
            need(not g[1] or g[1]<=bank.day(t),'Договор ещё действует')
            n=50000
        need(type(n) is int and 1<=n<=100000000,'Проверьте сумму')
        if op=='deposit':
            biz.pay(db,c,u,n,t,'В резерв холдинга')
            db.execute('UPDATE city_group SET balance=balance+? WHERE c=? AND u=?',(n,c,u))
        else:
            need(g[0]>=n,'Не хватает в резерве холдинга')
            db.execute('UPDATE city_group SET balance=balance-? WHERE c=? AND u=?',(n,c,u))
            if op=='withdraw':
                bank.log(db,c,u,t,'biz',n,n,'Из резерва холдинга')
            else:
                db.execute('UPDATE city_group SET sponsor=? WHERE c=? AND u=?',(bank.day(t+28*DAY),c,u))
                bank.to_fund(db,c,u,t,'biz',n,'Спонсор Кубка')
        return 'Спонсорство на 28 дней оформлено' if op=='sponsor' else 'Резерв обновлён'
    if op=='bid':
        a=bid_info(db,c,u,t)
        need(t<a['end'] and q.get('week')==a['w'] and not a['mine'],'Торги закончены или вы уже лидируете')
        need(type(n) is int and max(10000,a['price']+1000)<=n<=100000000,'Минимальный шаг 1 000 ₽')
        biz.pay(db,c,u,n,t,'Резерв на торгах · '+a['title'])
        if a['leader']:
            bank.log(db,c,a['leader'],t,'biz',a['price'],a['price'],'Ставку перебили · возврат резерва')
        db.execute('INSERT OR REPLACE INTO city_bid VALUES(?,?,?,?,0)',(c,a['w'],u,n))
        return 'Сумма зарезервирована'
    need(type(bid) is int, 'Выберите предприятие')
    b = biz.mine(db,c,u,bid)
    kind=b['kind']
    shares=biz.holders(db,bid)
    if op=='vote':
        tariff=q.get('tariff')
        need('revenue' in biz.KINDS[kind] and isinstance(tariff,str) and tariff in PRICES and len(shares)>1,'Выберите тариф')
        db.execute('INSERT OR REPLACE INTO city_vote VALUES(?,?,?)',(bid,u,tariff))
        votes=sum(shares.get(x,0) for x, in db.execute('SELECT u FROM city_vote WHERE biz=? AND choice=?',(bid,tariff)))
        if votes*2<=biz.scale(db,bid):
            return f'За тариф {votes/biz.unit(db,bid):g}% · нужно больше 50%'
        db.execute('DELETE FROM city_vote WHERE biz=?',(bid,))
        db.execute('INSERT INTO city_plan(biz,brand,zone,tariff) VALUES(?,?,?,?) ON CONFLICT(biz) DO UPDATE SET tariff=excluded.tariff',(bid,'',DEFAULT[kind],tariff))
        return 'Тариф принят большинством'
    # mine() above checks live membership in this chat. Any share may train staff, open branches and book broadcasts;
    # district, brand, supplier price and the squad need a 25% share.
    if op in ('configure','team'):
        need(manages(shares,u), 'Нужно не меньше 25% доли')
    p = plan(db,bid,kind)
    if op=='configure':
        zone,tariff=q.get('zone'),q.get('tariff')
        need(type(zone) is int and 0<=zone<len(ZONES) and isinstance(tariff,str) and tariff in PRICES,'Проверьте район и тариф')
        need(zone not in branch_zones(db,bid),'Здесь уже есть филиал')
        need(len(shares)==1 or tariff==p['tariff'],'По тарифу нужно голосование')
        ask=q.get('ask',0)
        need(type(ask) is int and (not ask or kind in SUPPLY),'Это предприятие не поставляет')
        need(not ask or min_ask(kind)<=ask<=MAX_ASK,f'Цена поставки от {min_ask(kind):,} до {MAX_ASK:,} ₽'.replace(',',' '))
        db.execute("""INSERT INTO city_plan(biz,brand,zone,tariff,supplier_price) VALUES(?,?,?,?,?)
            ON CONFLICT(biz) DO UPDATE SET brand=excluded.brand,zone=excluded.zone,tariff=excluded.tariff,supplier_price=excluded.supplier_price""",
            (bid,brand(q.get('name')),zone,tariff,ask))
        msg='Настройки предприятия сохранены'
    elif op=='branch':
        zone=q.get('zone')
        zones=branch_zones(db,bid)
        need('revenue' in biz.KINDS[kind] and kind!='fc' and len(zones)<3,'Доступно до трёх филиалов')
        need(type(zone) is int and 0<=zone<len(ZONES) and zone!=p['zone'] and zone not in zones,'Выберите свободный район')
        import season
        full=biz.KINDS[kind]['price']//3
        cost=season.price(db,full,t)    # Новогодняя распродажа: −30% until the season ends
        # The card shows branchCost; a page that still sends the full price is charged the sale price too.
        need(type(n) is int and n in (cost,full),'Цена изменилась')
        n=cost
        label='Открытие филиала'+(' · распродажа −30%' if cost<full else '')
        biz.pay(db,c,u,n,t,label)
        bank.to_fund(db,c,u,t,'biz',n,label)
        db.execute('INSERT INTO city_branch VALUES(?,?,?)',(bid,zone,n))
        db.execute('UPDATE biz SET invested=invested+? WHERE id=?',(n,bid))
        db.execute('INSERT OR IGNORE INTO city_plan(biz,brand,zone,tariff) VALUES(?,?,?,?)',(bid,'',DEFAULT[kind],'normal'))
        season.invest(db,c,{u:n},t)
        msg='Открыт филиал · '+ZONES[zone]
    elif op=='train':
        need('revenue' in biz.KINDS[kind] and p['quality']<3 and q.get('level')==p['quality'],'Проверьте уровень команды')
        cost=max(1500,b['invested']//40)
        need(q.get('cost')==cost,'Стоимость изменилась')
        biz.pay(db,c,u,cost,t,'Повышение квалификации')
        bank.to_fund(db,c,u,t,'biz',cost,'Обучение')
        db.execute("""INSERT INTO city_plan(biz,brand,zone,tariff,quality) VALUES(?,?,?,?,1)
            ON CONFLICT(biz) DO UPDATE SET quality=quality+1""",(bid,'',DEFAULT[kind],'normal'))
        msg='Квалификация команды повышена'
    elif op=='supply':
        seller=q.get('seller')
        need(type(seller) is int and not supply(db,bid,bank.day(t+DAY)),'Уже есть действующая поставка')
        src=supplier(db,c,bid,kind,seller,n)
        biz.pay(db,c,u,n,t,'Поставка от №'+str(seller))
        biz.week_of(db,src,t)
        db.execute('UPDATE biz SET kassa=kassa+?,week_in=week_in+?,total_in=total_in+? WHERE id=?',(n,n,n,seller))
        db.execute('INSERT INTO city_contract VALUES(?,?,?,?,?)',(bid,seller,n,t,bank.day(t+7*DAY)))
        biz.note(db,src,t,'earn',n,'Поставка для №'+str(bid))
        msg='Поставка на 7 дней · +14 к спросу'
    elif op=='broadcast':
        import sport
        i=q.get('match')
        x=sport.feed.events.get(i) if type(i) is int else None
        need(kind=='bar' and x and x['s']=='NotStarted' and t<x['t'] and bank.day(x['t'])==bank.day(t),'Выберите сегодняшний матч до начала')
        db.execute("""INSERT INTO city_plan(biz,brand,zone,tariff,broadcast,broadcast_day) VALUES(?,?,?,?,?,?)
            ON CONFLICT(biz) DO UPDATE SET broadcast=excluded.broadcast,broadcast_day=excluded.broadcast_day""",
            (bid,'',DEFAULT[kind],'normal',i,bank.day(t+DAY)))
        msg='Зал забронирован · +20 к спросу на ближайший расчёт'
    elif op=='team':
        idx=q.get('role')
        need(kind=='fc' and type(idx) is int and 0<=idx<len(ROLES),'Выберите направление')
        level=team(db,bid)[idx]
        selling=q.get('sell') is True
        need(q.get('level')==level and (idx>=3 and level>0 if selling else level<5),'Состав уже изменился')
        amount=50000
        if selling:
            for owner,part in biz.split(25000,shares).items():
                if part:bank.log(db,c,owner,t,'biz',part,part,'Трансфер · '+ROLES[idx])
        else:
            biz.pay(db,c,u,amount,t,ROLES[idx])
            bank.to_fund(db,c,u,t,'biz',amount,ROLES[idx])
        db.execute('INSERT OR REPLACE INTO city_team VALUES(?,?,?)',(bid,idx,level+(-1 if selling else 1)))
        msg=ROLES[idx]+' · '+('продажа' if selling else 'усиление')
    else:
        need(False,'Нет такого действия')
    biz.note(db,b,t,'plan',0,msg)
    return msg


def sponsors(db,c,t):
    return [badge+' '+name for name,badge in db.execute(
        '''SELECT name,badge FROM (SELECT name,badge,sponsor FROM city_group WHERE c=?
            UNION ALL SELECT name,badge,sponsor FROM joint38 WHERE c=?)
            WHERE sponsor>? ORDER BY sponsor DESC,name LIMIT 12''',(c,c,bank.day(t)))]


def info(db,c,u,t,mine):
    import business as biz
    import sport
    a=bid_info(db,c,u,t)
    a['leader']=biz.name_of(db,c,a['leader']) if a['leader'] else ''
    group=db.execute('SELECT name,badge,balance,sponsor FROM city_group WHERE c=? AND u=?',(c,u)).fetchone()
    for b in mine:
        bid=b['id']
        b.update(branches=branch_zones(db,bid),rating=reputation(db,bid,b['plan']['quality']),
                 records=[list(r) for r in db.execute('SELECT d,sales,base,wages,manager,traffic,impact FROM city_day WHERE biz=? ORDER BY d DESC LIMIT 14',(bid,))],
                 delivery=supply(db,bid,bank.day(t+DAY)), team=team(db,bid) if b['kind']=='fc' else None,
                 vote=list(db.execute('SELECT choice,sum(bp)*10000.0/scale FROM city_vote JOIN biz_ownership USING(biz,u) WHERE biz=? GROUP BY choice',(bid,))),
                 configured=bool(b['kind'] in EXTRA or first(db,'SELECT 1 FROM city_plan WHERE biz=?',bid)))
    # No amounts on the public map. Both ends must still be in this club.
    routes=[dict(src=src,dst=dst,until=end) for src,dst,end in db.execute("""
        SELECT d.seller,d.buyer,d.expires FROM city_contract d
        JOIN biz s ON s.id=d.seller JOIN biz b ON b.id=d.buyer
        WHERE s.c=? AND b.c=? AND s.status='live' AND b.status='live' AND d.expires>=?
        ORDER BY d.buyer""",(c,c,bank.day(t+DAY)))]
    return dict(routes=routes,joint=joint.info(db,c,u,t),zones=ZONES,prices=PRICES,location=LOCATION,supply=SUPPLY,roles=ROLES,
                news=[event(c,bank.day(t+i*DAY)) for i in (1,2,3)],auction=a,
                group=dict(zip(('name','badge','balance','sponsor'),group)) if group else None,
                partners=sponsors(db,c,t),league=fixtures(db,c,t),
                broadcasts=[dict(id=x['id'],title=x['h']+' — '+x['a']) for x in sport.feed.events.copy().values()
                            if x.get('s')=='NotStarted' and t<x['t'] and bank.day(x['t'])==bank.day(t)][:60])
