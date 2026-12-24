"""Госзаказ: weekly city contracts for teams of businesses. Runs inside the business write transaction.

Week (Moscow time)
- Monday: up to 2 random scenarios are drawn for every club that has live businesses and announced in the group.
  A scenario is drawn only if at least 2 teams with no common member could fill at least one of its roles,
  only from the tiers open on that date, and only if the club fund can pay its budget.
- Until Wednesday 20:00 a team (a joint holding, or one player with the firms they mainly own outside holdings)
  submits a sealed price up to the budget and puts its own businesses into the roles. A team can change its bid.
  Подряд: a role can also go to another team's business. That team confirms before the bids close,
  otherwise the role counts as empty. The subcontractor's business is paid its part like the team's own businesses.
- Wednesday 20:00: the lowest price wins after a 5% discount per upgrade level of the participating firms
  (sum of levels above 1, at most 30%). A single bid is paid at most 80% of the budget; bids of teams
  that share a member (a player in a holding who also bids alone) count as one bid for this cap.
  Every empty role sends 25% of the payment back to the fund. No bids: the budget is added to next week's first contract.
- Thursday to Monday: the payment reaches the cash desks of the participating firms in 5 equal daily parts
  and is distributed to the owners by shares like ordinary revenue.
  A firm with an active contract cannot be sold to the club; if it leaves anyway, its remaining parts return to the fund.

Money only moves out of the club fund: the firms' part is taken from the fund when the contract is awarded.
"""
from datetime import date, timedelta
from secrets import randbelow
import json
import os

import bank
from bank import need, first

DAY = 86400
PER_WEEK = 2
CLOSE = 2 * DAY + 20 * 3600          # Wednesday 20:00 after Monday 00:00
PARTS = 5                            # daily payment parts
SINGLE = 80                          # percent of the budget a lone bid may get at most
MISSING = 25                         # percent of the payment returned to the fund per empty role
DISCOUNT = 5                         # percent per upgrade level of the participating firms
MAX_DISCOUNT = 30
FLOOR = 50                           # percent of the budget a bid must ask at least
CAP = 800_000
# Tier 1 only for two weeks, then tiers 1–2 for two weeks, then all tiers.
START = os.environ.get('GOV_START', '2026-12-21')
SCHEDULE = ((14, 1), (28, 2))

# (tier, title, budget from, budget to in thousands, 'role=kind,kind; role=kind')
SCENARIOS = [
    (1, 'День города', 11, 21, 'угощение=pizza,kiosk; оформление=flowers,store'),
    (1, 'Ночная трасса', 14, 28, 'топливо=gas,wash; перекус=kiosk,coffee'),
    (1, 'Выпускной', 13, 26, 'букеты=flowers,store; банкет=pizza,coffee'),
    (1, '8 Марта', 13, 26, 'цветы=flowers,kiosk; доставка=taxi,gas'),
    (1, 'Субботник', 11, 22, 'инвентарь=store,kiosk; обед=pizza,farm'),
    (1, 'Автопробег', 22, 44, 'топливо=gas,taxi; мойка=wash,gas'),
    (1, 'Свадьба', 22, 43, 'цветы=flowers; угощение=pizza,coffee; трансфер=taxi,gas'),
    (1, 'Дворовое дерби', 12, 24, 'еда=pizza,kiosk; напитки=coffee,store'),
    (1, 'Ярмарка', 11, 22, 'продукты=farm,store; уличная еда=kiosk,pizza'),
    (1, 'День учителя', 13, 26, 'букеты=flowers,store; кофе-брейк=coffee,pizza'),
    (1, 'Кино под открытым небом', 16, 32, 'перекус=kiosk,pizza; парковка=gas,wash'),
    (1, 'Новогодняя ёлка', 13, 26, 'украшения=flowers,store; горячее=coffee,pizza'),
    (1, 'Марафон', 11, 22, 'вода=kiosk,store; финишный обед=pizza,farm'),
    (1, '1 сентября', 13, 26, 'цветы=flowers,kiosk; подвоз детей=taxi,gas'),
    (1, 'Ремонт трассы', 22, 44, 'заправка техники=gas; обеды рабочим=pizza,coffee'),
    (1, 'Корпоратив', 13, 26, 'еда=pizza,coffee; оформление=flowers,store'),
    (1, 'Фестиваль уличной еды', 10, 21, 'первая точка=pizza,kiosk; вторая точка=coffee,farm'),
    (1, 'Ралли', 22, 44, 'топливо=gas; мойка=wash,taxi'),
    (1, 'День влюблённых', 10, 21, 'цветы=flowers; ужин=pizza,coffee'),
    (1, 'Ночной рынок', 17, 35, 'товары=store,kiosk; генераторы=gas,factory'),
    (2, 'Футбольный вечер', 28, 57, 'трансляция=bar,club; ставки=book,slots'),
    (2, 'Распродажа', 31, 62, 'зал=super,store; склад=depot,factory'),
    (2, 'Конференция', 48, 95, 'зал=office,club; кейтеринг=pizza,food; трансфер=taxi,gas'),
    (2, 'Школьные обеды', 25, 50, 'производство=food,farm; доставка=depot,taxi'),
    (2, 'Вечеринка года', 48, 96, 'площадка=club,bar; напитки=super,store; такси=taxi,gas'),
    (2, 'Зимняя логистика', 34, 69, 'хранение=depot,super; топливо=gas,factory'),
    (2, 'Турнир по покеру', 29, 58, 'зал=club,office; игры=slots,book'),
    (2, 'Ремонт школы', 31, 62, 'работы=factory,depot; материалы=store,super'),
    (2, 'Хакатон', 22, 44, 'офис=office,factory; еда=pizza,coffee'),
    (2, 'Чёрная пятница', 25, 51, 'продажи=super,store; выдача=depot,kiosk'),
    (2, 'Ночь казино', 26, 53, 'автоматы=slots; бар=bar,club'),
    (2, 'Финал кубка', 45, 89, 'трансляция=bar; ставки=book; еда=pizza,food'),
    (2, 'Аукцион залогов', 28, 56, 'оценка=pawn,store; хранение=depot,super'),
    (2, 'Ремонт дорог', 27, 54, 'техника=factory,depot; топливо=gas'),
    (2, 'Главная ёлка города', 28, 57, 'украшения=flowers,super; монтаж=factory,depot'),
    (2, 'Пивной фестиваль', 36, 71, 'бар=bar,club; закуски=food,pizza'),
    (2, 'Выставка', 27, 55, 'площадка=office,super; оформление=flowers,store'),
    (2, 'Сессия', 13, 26, 'кофе=coffee,kiosk; ночная доставка=taxi,pizza'),
    (3, 'Стройка стадиона', 88, 177, 'стройка=build,factory; материалы=plant,depot; доставка=taxi,gas'),
    (3, 'Деловой форум', 305, 611, 'размещение=hotel,office; трансфер=air,taxi; оформление=flowers,store'),
    (3, 'Матч сезона', 176, 352, 'стадион=fc,bar; ставки=book,slots; афтерпати=club,hotel'),
    (3, 'Транспортный узел', 681, 800, 'топливо=oil,gas; хранение=depot,mall; обслуживание=wash,factory'),
    (3, 'Новый квартал', 111, 222, 'стройка=build; материалы=plant,depot; магазин района=super,store'),
    (3, 'Туристический сезон', 658, 800, 'перелёт=air; проживание=hotel; экскурсии=taxi,mall'),
    (3, 'Открытие ТЦ', 135, 270, 'здание=mall,build; арендаторы=super,store; фуд-корт=pizza,food'),
    (3, 'Энергокризис', 635, 800, 'топливо=oil,gas; генерация=plant,factory'),
    (3, 'Сборы команды', 425, 800, 'база=fc,hotel; питание=food,farm; перелёт=air,taxi'),
    (3, 'Международная выставка', 409, 800, 'павильоны=mall,office; гости=hotel; логистика=depot,air'),
    (3, 'Реконструкция набережной', 117, 234, 'стройка=build,factory; материалы=plant; благоустройство=flowers,wash'),
    (3, 'Чемпионат мира', 650, 800, 'стадион=fc; проживание=hotel,club; перелёты=air; ставки=book'),
]


def roles(i):
    """[(role name, [kinds])] of scenario i."""
    out = []
    for part in SCENARIOS[i][4].split(';'):
        name, kinds = part.strip().split('=')
        out.append((name.strip(), [k.strip() for k in kinds.split(',')]))
    return out


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS gov_week(c INTEGER,w INTEGER,PRIMARY KEY(c,w));
    CREATE TABLE IF NOT EXISTS gov_carry(c INTEGER PRIMARY KEY,n INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS gov_contract(id INTEGER PRIMARY KEY,c INTEGER,w INTEGER,scenario INTEGER,tier INTEGER,
        budget INTEGER,carry INTEGER NOT NULL DEFAULT 0,deadline INTEGER,status TEXT NOT NULL DEFAULT 'open',
        team TEXT,team_name TEXT,price INTEGER,pay INTEGER,firms_pay INTEGER,bids INTEGER,start TEXT,parts INTEGER NOT NULL DEFAULT 0,t INTEGER);
    CREATE INDEX IF NOT EXISTS gov_contract_c ON gov_contract(c,status);
    CREATE TABLE IF NOT EXISTS gov_bid(contract INTEGER,team TEXT,u TEXT,price INTEGER,roles TEXT,t INTEGER,PRIMARY KEY(contract,team));
    CREATE TABLE IF NOT EXISTS gov_role(contract INTEGER,role INTEGER,biz INTEGER,share INTEGER,paid INTEGER NOT NULL DEFAULT 0,
        gone INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(contract,role));
    CREATE TABLE IF NOT EXISTS gov_sub(contract INTEGER,team TEXT,biz INTEGER,owner TEXT,status TEXT NOT NULL DEFAULT 'wait',
        u TEXT,t INTEGER,PRIMARY KEY(contract,team,biz));
    CREATE INDEX IF NOT EXISTS gov_role_biz ON gov_role(biz);
    CREATE TABLE IF NOT EXISTS gov_notice(c INTEGER,v INTEGER,PRIMARY KEY(c,v));
    """)


def tiers(d):
    """Highest tier open on the Moscow date d (ISO)."""
    days = (date.fromisoformat(d) - date.fromisoformat(START)).days
    for until, tier in SCHEDULE:
        if days < until:
            return tier
    return 3


def money(n):
    return f'{n:,}'.replace(',', ' ') + ' ₽'


# ---------------------------------------------------------------- teams

def teams(db, c):
    """{key: dict(name, members, firms)} — every joint holding, and every player with live firms they mainly own outside holdings."""
    import business as biz
    import joint
    out = {}
    for h, name in db.execute('SELECT id,name FROM joint38 WHERE c=? ORDER BY id', (c,)).fetchall():
        firms = [biz.row(db, i) for i in joint.firms(db, h)]
        firms = [b for b in firms if b and b['status'] == 'live']
        if firms:
            out['h' + str(h)] = dict(name=name or 'Холдинг', members=set(joint.members(db, c, h)), firms=firms)
    for b in biz.live(db, c):
        if joint.holding(db, b['id']):
            continue
        u = biz.major(db, b['id'])
        if u is None:
            continue
        team = out.setdefault('u' + u, dict(name=biz.name_of(db, c, u), members={u}, firms=[]))
        team['firms'].append(b)
    return out


def fits(team, scenario):
    kinds = {b['kind'] for b in team['firms']}
    return any(kinds.intersection(k) for _, k in roles(scenario))


def rivals(groups):
    """True when at least two of the member sets have no player in common.
    One player in a holding and alone, or in two holdings, is not their own competitor."""
    groups = [set(x) for x in groups]
    return any(not a & b for n, a in enumerate(groups) for b in groups[n + 1:])


def eligible(db, c, top):
    all_ = teams(db, c)
    return [i for i, s in enumerate(SCENARIOS)
            if s[0] <= top and rivals([x['members'] for x in all_.values() if fits(x, i)])]


def busy(db, bid):
    """True while the firm has an active contract paying into it."""
    return bool(first(db, """SELECT 1 FROM gov_role r JOIN gov_contract g ON g.id=r.contract
                             WHERE r.biz=? AND r.gone=0 AND g.status='active'""", bid))


# ---------------------------------------------------------------- the week

def pick(lo, hi):
    return (lo + randbelow(hi - lo + 1)) * 1000 if hi > lo else lo * 1000


def draw(db, c, t):
    import business as biz
    w = bank.week(t)
    if not db.execute('INSERT OR IGNORE INTO gov_week VALUES(?,?)', (c, w)).rowcount:
        return []
    if t >= w + CLOSE:
        return []
    pool = eligible(db, c, tiers(bank.day(t)))
    carry = first(db, 'SELECT n FROM gov_carry WHERE c=?', c)
    made = []
    reserved = 0
    while pool and len(made) < PER_WEEK:
        available = bank.fund_total(db, c) - reserved
        i = pool[randbelow(len(pool))]
        tier, title, lo, hi, _ = SCENARIOS[i]
        budget = pick(lo, hi)
        if budget > available:
            cheaper = [x for x in pool if SCENARIOS[x][2] * 1000 <= available]
            if not cheaper:
                break
            i = cheaper[randbelow(len(cheaper))]
            tier, title, lo, hi, _ = SCENARIOS[i]
            budget = pick(lo, min(hi, available // 1000))
        bonus = 0
        if carry and not made:
            bonus = max(0, min(carry, CAP - budget, available - budget))
            db.execute('UPDATE gov_carry SET n=0 WHERE c=?', (c,))
        pool.remove(i)
        cid = db.execute('INSERT INTO gov_contract(c,w,scenario,tier,budget,carry,deadline,t) VALUES(?,?,?,?,?,?,?,?)',
                         (c, w, i, tier, budget + bonus, bonus, w + CLOSE, t)).lastrowid
        reserved += budget + bonus
        made.append(cid)
    if made:
        lines = []
        for n, cid in enumerate(made, 1):
            g = contract(db, cid)
            need_ = '; '.join(f"{name} ({' / '.join(biz.KINDS[k]['name'] for k in kinds)})" for name, kinds in roles(g['scenario']))
            lines.append(f"{n}. {SCENARIOS[g['scenario']][1]} · бюджет до {money(g['budget'])}\n   {need_}")
        biz.post(db, c, '🏛 Госзаказы недели\n' + '\n'.join(lines) +
                 '\nЗакрытые заявки до среды 20:00 в разделе «Бизнес» → «Госзаказ». Цена от половины бюджета. Побеждает самая низкая цена за весь заказ: пустая роль при сравнении добавляет 25%, уровни бизнесов дают скидку.')
    return made


def contract(db, cid):
    cols = ('id', 'c', 'w', 'scenario', 'tier', 'budget', 'carry', 'deadline', 'status', 'team', 'team_name',
            'price', 'pay', 'firms_pay', 'bids', 'start', 'parts', 't')
    r = db.execute('SELECT ' + ','.join(cols) + ' FROM gov_contract WHERE id=?', (cid,)).fetchone()
    return dict(zip(cols, r)) if r else None


def discount(db, firm_ids):
    import business as biz
    levels = sum(max(0, (biz.row(db, i) or {}).get('level', 1) - 1) for i in firm_ids)
    return min(MAX_DISCOUNT, DISCOUNT * levels)


def score(db, bid):
    """Price for the whole order: each empty role adds back the 25% it will be short, then the level discount."""
    ids = [i for i in bid['roles'] if i]
    empty = len(bid['roles']) - len(ids)
    return bid['price'] * (100 - discount(db, ids)) * 100 // max(1, 100 - MISSING * empty)


def floor(g):
    return g['budget'] * FLOOR // 100


def own_bid(db, cid, team, bid):
    """True when the team that owns the business already put it into its own bid in this contract."""
    r = db.execute('SELECT roles FROM gov_bid WHERE contract=? AND team=?', (cid, team)).fetchone()
    return bool(r and bid in json.loads(r[0]))


def lent(db, cid, team, bid):
    """The other team the owner already confirmed this business to as a subcontractor in this contract, if any."""
    r = db.execute("SELECT team FROM gov_sub WHERE contract=? AND biz=? AND owner=? AND status='yes' AND team<>?",
                   (cid, bid, team, team)).fetchone()
    return r[0] if r else None


def bids(db, cid):
    cols = ('team', 'u', 'price', 'roles', 't')
    out = []
    for r in db.execute('SELECT team,u,price,roles,t FROM gov_bid WHERE contract=? ORDER BY t,rowid', (cid,)):
        b = dict(zip(cols, r))
        b['roles'] = json.loads(b['roles'])
        b['team_name'] = b['team']
        out.append(b)
    return out


def owner_of(owners, bid):
    return next((k for k, v in owners.items() if any(b['id'] == bid for b in v['firms'])), None)


def subcontracts(db, cid, team, status=None):
    """{business id: (owner team, status)} the team asked other teams for in this contract."""
    sql = 'SELECT biz,owner,status FROM gov_sub WHERE contract=? AND team=?' + (' AND status=?' if status else '')
    return {b: (o, st) for b, o, st in db.execute(sql, (cid, team, status) if status else (cid, team))}


def counts(db, owners, cid, team, bid):
    """True when the business will really work for this team: its own, or a confirmed subcontract of the team that still owns it."""
    if not bid or busy(db, bid):
        return False
    owner = owner_of(owners, bid)
    if owner is None:
        return False
    if owner == team:
        return True
    sub = subcontracts(db, cid, team).get(bid)
    # One business works for one bid of a contract: the owner's own bid comes first,
    # then the first team that got a confirmed subcontract.
    if not (sub and sub == (owner, 'yes')) or own_bid(db, cid, owner, bid):
        return False
    first_ = db.execute("SELECT team FROM gov_sub WHERE contract=? AND biz=? AND owner=? AND status='yes' ORDER BY t,rowid LIMIT 1",
                        (cid, bid, owner)).fetchone()
    return bool(first_ and first_[0] == team)


def taken(db, owners, c, cid, bid):
    """True when the business already works for a bid in another open contract of the club."""
    owner = owner_of(owners, bid)
    for other, team, raw in db.execute("""SELECT b.contract,b.team,b.roles FROM gov_bid b JOIN gov_contract g ON g.id=b.contract
                                       WHERE g.c=? AND g.status='open' AND b.contract<>?""", (c, cid)).fetchall():
        if bid in json.loads(raw) and (team == owner or subcontracts(db, other, team).get(bid) == (owner, 'yes')):
            return True
    return False


def evaluated(db,owners,cid,bid):
    """Use exactly the same confirmed roles in the preview and in the award."""
    return dict(bid,roles=[i if counts(db,owners,cid,bid['team'],i) else None for i in bid['roles']])


def award(db, g, t):
    import business as biz
    c = g['c']
    title = SCENARIOS[g['scenario']][1]
    offers = bids(db, g['id'])
    # Firms that left the team, closed, or already work on another contract count as empty roles.
    owners = teams(db, c)
    offers = [evaluated(db,owners,g['id'],b) for b in offers]
    offers = [b for b in offers if any(b['roles']) and b['price'] >= floor(g)]
    if not offers:
        db.execute("UPDATE gov_contract SET status='void',bids=0 WHERE id=?", (g['id'],))
        db.execute('INSERT INTO gov_carry VALUES(?,?) ON CONFLICT(c) DO UPDATE SET n=n+excluded.n', (c, g['budget']))
        biz.post(db, c, f'🏛 Госзаказ «{title}»: заявок нет. Бюджет {money(g["budget"])} переходит на следующую неделю')
        return
    offers.sort(key=lambda b: (score(db, b), b['price'], b['t']))
    win = offers[0]
    # Bids of teams that share a player are one competitor: a decoy second bid does not lift the 80% cap.
    people = [(owners[b['team']]['members'] if b['team'] in owners else set()) | {b['u']} for b in offers]
    pay = win['price'] if rivals(people) else min(win['price'], g['budget'] * SINGLE // 100)
    filled = [(n, i) for n, i in enumerate(win['roles']) if i]
    missing = len(roles(g['scenario'])) - len(filled)
    firms_pay = pay * max(0, 100 - MISSING * missing) // 100
    firms_pay = max(0, min(firms_pay, bank.fund_total(db, c)))
    if firms_pay:
        db.execute("INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?,?,?,'gov',?,?)",
                   (c, win['u'], t, -firms_pay, 'Госзаказ · ' + title))
    each = firms_pay // len(filled)
    for k, (n, i) in enumerate(filled):
        share = each + (firms_pay - each * len(filled) if k == 0 else 0)
        db.execute('INSERT INTO gov_role(contract,role,biz,share) VALUES(?,?,?,?)', (g['id'], n, i, share))
    team_name = owners.get(win['team'], {}).get('name') or win['team_name']
    db.execute("""UPDATE gov_contract SET status='active',team=?,team_name=?,price=?,pay=?,firms_pay=?,bids=?,start=? WHERE id=?""",
               (win['team'], team_name, win['price'], pay, firms_pay, len(offers), bank.day(t + DAY), g['id']))
    subs = set(subcontracts(db, g['id'], win['team'], 'yes'))
    names = ', '.join(biz.KINDS[biz.row(db, i)['kind']]['name'] + (' · подряд' if i in subs else '') for _, i in filled)
    extra = f' · {missing} роль без исполнителя, 25% в фонд' if missing == 1 else f' · ролей без исполнителя: {missing}, {MISSING * missing}% в фонд' if missing else ''
    biz.post(db, c, f'🏛 Госзаказ «{title}» выиграл {team_name} ({names}). Заявок: {len(offers)}. '
                    f'Оплата придёт в кассы бизнесов за 5 дней{extra}')


def pay_day(db, g, t):
    import business as biz
    import economy
    if not g['start']:
        return
    due = min(PARTS, (date.fromisoformat(bank.day(t)) - date.fromisoformat(g['start'])).days + 1)
    parts = g['parts']
    title = SCENARIOS[g['scenario']][1]
    while parts < due:
        parts += 1
        for role, bid, share, paid, gone in db.execute(
                'SELECT role,biz,share,paid,gone FROM gov_role WHERE contract=? ORDER BY role', (g['id'],)).fetchall():
            if gone:
                continue
            b = biz.row(db, bid)
            if not b or b['status'] != 'live':
                if share - paid > 0:
                    bank.to_fund(db, g['c'], '', t, 'gov', share - paid, f'Госзаказ · {title} · возврат доли выбывшего бизнеса')
                db.execute('UPDATE gov_role SET gone=1 WHERE contract=? AND role=?', (g['id'], role))
                continue
            n = share - paid if parts == PARTS else share // PARTS
            if n <= 0:
                continue
            b = biz.week_of(db, b, t)
            # week_gov keeps this out of the weekly turnover ceiling of slots and bookmakers (business.earn).
            db.execute('UPDATE biz SET kassa=kassa+?,week_in=week_in+?,week_gov=week_gov+?,total_in=total_in+? WHERE id=?', (n, n, n, n, bid))
            db.execute('UPDATE gov_role SET paid=paid+? WHERE contract=? AND role=?', (n, g['id'], role))
            biz.note(db, b, t, 'earn', n, f'Госзаказ «{title}» · часть {parts} из {PARTS}')
            if economy.started(db, g['c']) and b['kind'] != 'pawn':
                biz.collect(db, b, t, auto=True)
    db.execute('UPDATE gov_contract SET parts=?,status=? WHERE id=?', (parts, 'done' if parts >= PARTS else 'active', g['id']))


RULES_NOTE = ('🏛 Госзаказ: новые правила\n\n'
              '1. Сравнивается цена за весь заказ. Раньше побеждала самая низкая цена, даже если у команды закрыта '
              'только половина ролей: полный состав проигрывал тому, кто взял одну роль и поставил цену пониже. '
              'Теперь каждая пустая роль при сравнении добавляет к цене 25% — ровно столько у победителя потом '
              'срезается за неё. Пример: 10 000 ₽ с одной пустой ролью сравниваются как 13 333 ₽, и полная команда '
              'за 13 000 ₽ выигрывает. Платят по настоящей цене, пересчёт нужен только для сравнения.\n'
              '2. Один бизнес — одна заявка на госзаказ. Нельзя поставить бизнес в свою заявку и одновременно '
              'отдать его на подряд другой команде в том же заказе: так можно было увидеть расчёт конкурента и перебить его. '
              'Если так уже вышло, бизнес работает на заявку своего владельца, а у другой команды роль считается пустой.\n'
              '3. Цена — от половины бюджета. Заявка за 1 ₽ больше не может сорвать заказ остальным.\n\n'
              'Заявки можно поменять до среды 20:00 в разделе «Бизнес» → «Госзаказ».')


def notice(db, c):
    """Tell the group once about the rule change, and about bids it already affects."""
    if not db.execute('INSERT OR IGNORE INTO gov_notice VALUES(?,1)', (c,)).rowcount:
        return
    if not first(db, 'SELECT 1 FROM gov_contract WHERE c=?', c):
        return   # a club that never had contracts learns the rules from the weekly post
    import business as biz
    owners = teams(db, c)
    lines = []
    for cid, scenario, budget in db.execute("SELECT id,scenario,budget FROM gov_contract WHERE c=? AND status='open'", (c,)).fetchall():
        title = SCENARIOS[scenario][1]
        for team, bid, owner in db.execute("SELECT team,biz,owner FROM gov_sub WHERE contract=? AND status='yes'", (cid,)).fetchall():
            if own_bid(db, cid, owner, bid):
                f = biz.row(db, bid)
                lines.append(f"• «{title}»: {biz.KINDS[f['kind']]['name'] if f else 'бизнес'} команды "
                             f"{owners.get(owner, {}).get('name', '')} стоит и в своей заявке, и на подряде у "
                             f"{owners.get(team, {}).get('name', '')}. Сейчас бизнес засчитан своему владельцу")
        if first(db, 'SELECT 1 FROM gov_bid WHERE contract=? AND price<?', cid, budget * FLOOR // 100):
            lines.append(f'• «{title}»: есть заявки ниже {money(budget * FLOOR // 100)}. Их нужно поднять, иначе они не участвуют')
    biz.post(db, c, RULES_NOTE + ('\n\nЧто это меняет в заявках этой недели:\n' + '\n'.join(lines) if lines else ''))


def tick(db, t):
    for c, in db.execute("SELECT DISTINCT c FROM biz WHERE status='live'").fetchall():
        notice(db, c)
        draw(db, c, t)
    for cid, in db.execute("SELECT id FROM gov_contract WHERE status='open' AND deadline<=? ORDER BY id", (t,)).fetchall():
        award(db, contract(db, cid), t)
    for cid, in db.execute("SELECT id FROM gov_contract WHERE status='active' ORDER BY id").fetchall():
        pay_day(db, contract(db, cid), t)


# ---------------------------------------------------------------- players

def open_contract(db, c, cid, t):
    need(type(cid) is int, 'Выберите госзаказ')
    g = contract(db, cid)
    need(g and g['c'] == c and g['status'] == 'open' and t < g['deadline'], 'Приём заявок закрыт')
    return g


def my_team(db, c, u, key):
    all_ = teams(db, c)
    need(isinstance(key, str) and key in all_ and u in all_[key]['members'], 'Выберите свою команду')
    return all_[key]


def place(db, c, u, q, t):
    import business as biz
    g = open_contract(db, c, q.get('contract'), t)
    key = q.get('team')
    team = my_team(db, c, u, key)
    price, chosen = q.get('price'), q.get('roles')
    need(type(price) is int and floor(g) <= price <= g['budget'], f"Цена от {money(floor(g))} до {money(g['budget'])}")
    need_roles = roles(g['scenario'])
    need(isinstance(chosen, list) and len(chosen) == len(need_roles)
         and all(x is None or type(x) is int for x in chosen), 'Проверьте роли')
    ids = [x for x in chosen if x]
    need(ids, 'Поставьте бизнес хотя бы в одну роль')
    need(len(ids) == len(set(ids)), 'Один бизнес занимает только одну роль')
    owners = teams(db, c)
    outside = {}
    for x, (name, kinds) in zip(chosen, need_roles):
        if x is None:
            continue
        owner = owner_of(owners, x)
        need(owner, 'Бизнес не найден')
        firm = next(b for b in owners[owner]['firms'] if b['id'] == x)
        need(firm['kind'] in kinds, f'В роль «{name}» подходит другой бизнес')
        need(not busy(db, x), 'Бизнес уже выполняет госзаказ')
        need(not taken(db, owners, c, g['id'], x), 'Бизнес уже заявлен в другом госзаказе')
        if owner != key:
            outside[x] = (owner, name)
            need(not own_bid(db, g['id'], owner, x), f"{owners[owner]['name']} уже поставили этот бизнес в свою заявку")
        else:
            other = lent(db, g['id'], key, x)
            need(not other, f"Этот бизнес уже на подряде у команды «{owners.get(other, {}).get('name', other)}» в этом госзаказе")
    db.execute('INSERT OR REPLACE INTO gov_bid VALUES(?,?,?,?,?,?)', (g['id'], key, u, price, json.dumps(chosen), t))
    old = subcontracts(db, g['id'], key)
    for x, (owner, st) in old.items():
        if outside.get(x, (None,))[0] != owner:
            db.execute('DELETE FROM gov_sub WHERE contract=? AND team=? AND biz=?', (g['id'], key, x))
    asked = []
    for x, (owner, name) in outside.items():
        if old.get(x, (None,))[0] != owner:
            db.execute('INSERT INTO gov_sub(contract,team,biz,owner,t) VALUES(?,?,?,?,?)', (g['id'], key, x, owner, t))
            firm = biz.row(db, x)
            asked.append(f"{owners[owner]['name']} ({biz.KINDS[firm['kind']]['name']} на роль «{name}»)")
    if asked:
        biz.post(db, c, f"🤝 Госзаказ «{SCENARIOS[g['scenario']][1]}»: {team['name']} зовёт на подряд " + ', '.join(asked) +
                 '. Подтвердить можно до среды 20:00 в разделе «Бизнес» → «Госзаказ»')
    waiting = sum(1 for x in outside if subcontracts(db, g['id'], key).get(x, (0, ''))[1] != 'yes')
    if waiting:
        return f'Заявка принята. Ждём подтверждения подряда: {waiting}. Без него роль считается пустой'
    return 'Заявка принята. Цену видите только вы и ваша команда'


def withdraw(db, c, u, q, t):
    g = open_contract(db, c, q.get('contract'), t)
    key = q.get('team')
    my_team(db, c, u, key)
    need(db.execute('DELETE FROM gov_bid WHERE contract=? AND team=?', (g['id'], key)).rowcount, 'Заявки нет')
    db.execute('DELETE FROM gov_sub WHERE contract=? AND team=?', (g['id'], key))
    return 'Заявка отозвана'


def answer(db, c, u, q, t):
    """The owner team of a business confirms or declines a subcontract."""
    g = open_contract(db, c, q.get('contract'), t)
    key, bid, yes = q.get('team'), q.get('biz'), q.get('yes')
    need(isinstance(key, str) and type(bid) is int and type(yes) is bool, 'Выберите подряд')
    r = db.execute('SELECT owner FROM gov_sub WHERE contract=? AND team=? AND biz=?', (g['id'], key, bid)).fetchone()
    need(r, 'Подряд уже отменён')
    owners = teams(db, c)
    owner = owner_of(owners, bid)
    need(owner == r[0] and u in owners[owner]['members'], 'Подтвердить может только команда, которой принадлежит бизнес')
    if yes:
        need(not busy(db, bid), 'Бизнес уже выполняет госзаказ')
        need(not taken(db, owners, c, g['id'], bid), 'Бизнес уже заявлен в другом госзаказе')
        need(not own_bid(db, g['id'], owner, bid), 'Этот бизнес уже в вашей заявке на этот госзаказ. Уберите его оттуда или откажитесь от подряда')
        need(not first(db, "SELECT 1 FROM gov_sub WHERE contract=? AND biz=? AND status='yes' AND team<>?", g['id'], bid, key),
             'Бизнес уже на подряде у другой команды')
    db.execute('UPDATE gov_sub SET status=?,u=?,t=? WHERE contract=? AND team=? AND biz=?',
               ('yes' if yes else 'no', u, t, g['id'], key, bid))
    return 'Подряд подтверждён' if yes else 'Вы отказались от подряда'


ACTIONS = ('govBid', 'govCancel', 'govSub')


def action(db, c, u, q, t):
    if q['op'] == 'govBid':
        return place(db, c, u, q, t)
    if q['op'] == 'govSub':
        return answer(db, c, u, q, t)
    return withdraw(db, c, u, q, t)


def info(db, c, u, t):
    import business as biz
    all_ = teams(db, c)
    mine_ = {k: v for k, v in all_.items() if u in v['members']}
    kname = lambda k: biz.KINDS[k]['name']
    out = []
    mine_ids = {b['id'] for v in mine_.values() for b in v['firms']}
    for r in db.execute("""SELECT id FROM gov_contract WHERE c=? AND (status IN ('open','active') OR w>=?)
                           ORDER BY w DESC,id LIMIT 6""", (c, bank.week(t) - 7 * DAY)).fetchall():
        g = contract(db, r[0])
        rs = roles(g['scenario'])
        item = dict(id=g['id'], title=SCENARIOS[g['scenario']][1], tier=g['tier'], budget=g['budget'], carry=g['carry'], floor=floor(g),
                    deadline=g['deadline'], status=g['status'], single=g['budget'] * SINGLE // 100,
                    roles=[dict(name=n, kinds=[dict(kind=k, name=kname(k)) for k in ks]) for n, ks in rs],
                    bids=first(db, 'SELECT count(*) FROM gov_bid WHERE contract=?', g['id']) if g['status'] == 'open' else g['bids'])
        if g['status'] == 'open':
            item['mine'], item['asks'] = [], []
            for b in bids(db, g['id']):
                subs = subcontracts(db, g['id'], b['team'])
                if b['team'] in mine_:
                    rated=evaluated(db,all_,g['id'],b)
                    valid=[i for i in rated['roles'] if i]
                    retained=max(0,100-MISSING*(len(rs)-len(valid)))
                    item['mine'].append(dict(team=b['team'], price=b['price'], roles=b['roles'],
                                             ready=rated['roles'], score=score(db,rated) if valid else None,
                                             ceiling=b['price']*retained//100 if valid else 0,
                                             single=min(b['price'],item['single'])*retained//100 if valid else 0,
                                             subs={str(k): st for k, (_, st) in subs.items()},
                                             discount=discount(db,valid), by=biz.name_of(db, c, b['u'])))
                for bid, (owner, st) in subs.items():
                    if owner in mine_ and bid in b['roles']:
                        f = biz.row(db, bid)
                        item['asks'].append(dict(team=b['team'], teamName=all_.get(b['team'], {}).get('name', ''), owner=owner,
                                                 biz=bid, kind=f['kind'], name=kname(f['kind']), status=st,
                                                 role=rs[b['roles'].index(bid)][0]))
            anyone = any(fits(v, g['scenario']) for v in all_.values())
            item['teams'] = [k for k, v in mine_.items() if anyone]
        else:
            firms = []
            subs = subcontracts(db, g['id'], g['team'] or '', 'yes')
            for role, bid, share, paid, gone in db.execute(
                    'SELECT role,biz,share,paid,gone FROM gov_role WHERE contract=? ORDER BY role', (g['id'],)):
                b = biz.row(db, bid)
                firms.append(dict(role=rs[role][0], id=bid, kind=b['kind'] if b else '', name=kname(b['kind']) if b else '',
                                  share=share, paid=paid, gone=bool(gone), sub=bid in subs))
            ours = g['team'] in mine_
            # Bids are sealed: the price stays with the winning team; a subcontractor sees only its own part.
            for f in firms:
                if not ours and f['id'] not in mine_ids:
                    f['share'] = f['paid'] = None
            item.update(winner=g['team_name'], price=g['price'] if ours else None, pay=g['pay'] if ours else None,
                        firmsPay=g['firms_pay'] if ours else None, parts=g['parts'], start=g['start'], firms=firms, ours=ours)
        out.append(item)
    my_teams = [dict(key=k, name=v['name'], holding=k.startswith('h'),
                     firms=[dict(id=b['id'], kind=b['kind'], name=kname(b['kind']), level=b['level'], busy=busy(db, b['id']))
                            for b in v['firms']]) for k, v in mine_.items()]
    w = bank.week(t)
    club = [dict(id=b['id'], kind=b['kind'], name=kname(b['kind']), level=b['level'], team=k, teamName=v['name'],
                 busy=busy(db, b['id'])) for k, v in all_.items() for b in v['firms']]
    # Public commemorative plaques survive the rolling six-contract feed.
    plaques=[dict(id=i,title=SCENARIOS[scenario][1],parts=n,winner=name,start=start,
                  completed=(date.fromisoformat(start)+timedelta(days=PARTS-1)).isoformat() if n==PARTS and start else None)
             for i,scenario,n,name,start in db.execute(
                 "SELECT id,scenario,parts,team_name,start FROM gov_contract WHERE c=? AND status IN ('active','done') ORDER BY id DESC",(c,))]
    return dict(plaques=plaques,contracts=out, teams=my_teams, club=club, tier=tiers(bank.day(t)), close=w + CLOSE, next=w + 7 * DAY,
                carry=first(db, 'SELECT n FROM gov_carry WHERE c=?', c),
                rules=dict(parts=PARTS, single=SINGLE, missing=MISSING, discount=DISCOUNT, maxDiscount=MAX_DISCOUNT, cap=CAP, floor=FLOOR))
