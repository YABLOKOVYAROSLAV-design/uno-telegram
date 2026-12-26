"""Новогодний сезон P28 Club, первая волна: снежинки, лавка, календарь, ёлка, задания, пропуск и распродажа.

The season starts the moment the first deploy of this module boots (launch) and ends on 8 January 2027
at 23:59:59 Moscow time. Everything here runs inside the caller's SQLite write transaction.

Money rules
- Every season ruble is paid from the club fund, one b11_fund row of kind 'season' and one wallet line of kind
  'season' per payment (pay_from_fund). Nothing is minted: the fund drops by exactly what the player receives.
  Each payment has its own key (season_paid), so a repeated request or tick never pays twice.
- Fund floor: below 3 000 000 ₽ season ruble rewards are halved, below 2 000 000 ₽ they stop. Snowflakes and toys
  keep dropping. The group gets one message when each floor is crossed.
- Season rubles go through bank.collect_user, so an overdue debt is paid first, like any other income.

Snowflakes (❄) are a separate per-player ledger (season_snow). They cannot be transferred or bought for rubles,
and at the end of the season the rest burns (one 'burn' line per player).
"""
import json
import re
import secrets
import sqlite3
import time
from datetime import date, timedelta

import bank
from bank import first, need

DAY = bank.DAY
LAST_DAY = '2027-01-08'
END = bank.midnight(LAST_DAY) + DAY - 1           # 08.01.2027 23:59:59 МСК
FLOOR_HALF = 3_000_000
FLOOR_STOP = 2_000_000

# Snowflakes
VISIT = 20                    # first visit of the day
MATCH_SNOW, WIN_SNOW = 10, 10
MATCH_CAP = 12                # matches a day that count for the season
PAIR_CAP = 4                  # matches a day of the same pair in a two-player game
TOUR_SNOW, TOUR_MIN = 30, 2   # tournament participation: at least two tournament matches that evening
PODIUM = (100, 60, 40)
KASSA_CAP = 40                # 1 ❄ per 1 000 ₽ of business income a day
BET_CAP = 30                  # 1 ❄ per 1 000 ₽ staked a day (casino, football, forecasts)
TASK_SNOW = {'easy': 40, 'medium': 60, 'hard': 90}
ALL_TASKS = 50
TOP3 = (300, 200, 100)

# Pass experience
MATCH_XP, TASK_XP, TOUR_XP = 10, 120, 40

# The club tree
GOAL = 3500
MARKS = ((25, 875), (50, 1750), (75, 2625), (100, 3500))
TREE_DAY_CAP = 150
MATCH_TOYS, BET_TOYS_RUB, TOUR_TOYS, TASK_TOYS, SALE_TOYS_RUB = 3, 1000, 10, 5, 5000
HAPPY_HOUR, HAPPY_BACK, HAPPY_CAP = 21, 20, 10_000
TREE_75, TREE_100, TREE_BOOST = 20_000, 30_000, 20

SALE = 30                     # percent off upgrades and branches

# Calendar ladder: (rubles, snowflakes) for steps 1..14. Steps 7 and 14 give a rare or legendary toy.
LADDER = [(3000, 15), (4000, 20), (5000, 25), (6000, 30), (7000, 35), (8000, 40), (10000, 45), (12000, 50),
          (14000, 55), (17000, 60), (20000, 65), (25000, 70), (32000, 75), (40000, 80)]
DROP = (2, 4, 6, 8, 10, 12, 3, 5, 7, 9, 11, 13)   # steps left out when the season has fewer than 14 days
RARE_STEPS = (7, 14)

TOYS = {'ball': ('Шар', 'common'), 'icicle': ('Сосулька', 'common'), 'cone': ('Шишка', 'common'),
        'bell': ('Колокольчик', 'common'), 'snowman': ('Снеговик', 'common'),
        'nutcracker': ('Щелкунчик', 'rare'), 'snowmaiden': ('Снегурочка', 'rare'), 'chimes': ('Куранты', 'rare'),
        'frost': ('Дед Мороз', 'legendary'), 'star': ('Звезда', 'legendary')}
COMMON = [k for k, v in TOYS.items() if v[1] == 'common']
RARE = [k for k, v in TOYS.items() if v[1] == 'rare']
LEGEND = [k for k, v in TOYS.items() if v[1] == 'legendary']

SHOP = {
    'rub': dict(name='Рубли', price=100, rub=1000, about='1 000 ₽ из фонда клуба'),
    'garland': dict(name='Буст «Гирлянда»', price=300, pct=25, days=3, about='+25% выручки одной фирмы на 3 дня'),
    'charm': dict(name='Оберег', price=250, about='Прощает один пропуск в календаре, один на сезон'),
    'chest': dict(name='Сундучок с игрушкой', price=120, about='Одна случайная игрушка коллекции'),
    'frame': dict(name='Рамка профиля «Иней»', price=400, cosmetic=True, about='Косметика, остаётся навсегда'),
    'table': dict(name='Скин столов «Зимний стол»', price=800, cosmetic=True, about='Новогоднее сукно и фишки у твоего места'),
    'title': dict(name='Титул «Дед Мороз клуба»', price=1500, cosmetic=True, about='Подпись под ником, навсегда'),
}
DEBTOR_OK = ('rub', 'charm')  # a player with an overdue debt may buy only these

# Daily tasks: code -> (title, metric, target). 'play:bag' counts counted matches of one game, 'win:duel' wins in it.
TASKS = {
    'easy': {'play2': ('Сыграй 2 партии за любыми столами', 'play', 2),
             'bag1': ('Сыграй в Мешок', 'play:bag', 1),
             'casino3k': ('Поставь в казино всего 3 000 ₽', 'casino', 3000),
             'chest': ('Открой сундучок в лавке', 'chest', 1)},
    'medium': {'games3': ('Сыграй в 3 разных игры', 'games', 3),
               'duelwin': ('Выиграй Снежную дуэль', 'win:duel', 1),
               'bet1k': ('Сделай ставку на спорт или прогноз от 1 000 ₽', 'bigbet', 1),
               'tree30': ('Повесь на ёлку 30 игрушек', 'tree', 30)},
    'hard': {'win2': ('Выиграй 2 партии у людей за столами', 'win', 2),
             'tour2': ('Сыграй 2 игры в Турнире дня', 'tour', 2),
             'biz': ('Улучши бизнес или открой филиал', 'biz', 1),
             'bag2500': ('Выиграй Мешок со ставкой от 2 500 ₽', 'bagwin', 1)},
}
WIN_TOY = 15                  # percent: the winner of Мешок or Снежная дуэль finds a toy
BAG_BIG = 2500                # stake for «выиграй Мешок со ставкой от 2 500 ₽»
TIERS = ('easy', 'medium', 'hard')


def _pass_levels():
    out = []
    for lv in range(1, 31):
        cost = 150 if lv <= 10 else 250 if lv <= 20 else 350
        rub = {5: 2000, 10: 5000, 15: 3000, 20: 8000, 25: 4000, 30: 15000}.get(lv)
        if rub is None:
            rub = (1000, 1500, 2000, 2500, 3000, 3500)[(lv - 1) // 5]
        boost = {5: 25, 10: 25, 15: 35, 20: 35, 25: 50, 30: 50}.get(lv, 0)
        out.append(dict(level=lv, cost=cost, rub=rub, boost=boost, scope='all' if lv == 30 else 'firm'))
    total = 0
    for x in out:
        total += x['cost']
        x['xp'] = total
    return out


PASS = _pass_levels()
BOOST_DAYS = 3

LABEL = 'Новый год'


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS season_meta(k TEXT PRIMARY KEY,v INTEGER);
    CREATE TABLE IF NOT EXISTS season_snow(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,t INTEGER,d TEXT,src TEXT,n INTEGER,
        label TEXT,key TEXT,UNIQUE(c,u,key));
    CREATE INDEX IF NOT EXISTS season_snow_day ON season_snow(c,u,d,src);
    CREATE TABLE IF NOT EXISTS season_xp(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,t INTEGER,src TEXT,n INTEGER,key TEXT,
        UNIQUE(c,u,key));
    CREATE TABLE IF NOT EXISTS season_ev(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,t INTEGER,d TEXT,metric TEXT,n INTEGER,g TEXT);
    CREATE INDEX IF NOT EXISTS season_ev_day ON season_ev(c,u,d,metric);
    CREATE TABLE IF NOT EXISTS season_match(c INTEGER,g TEXT,rev INTEGER,u TEXT,d TEXT,t INTEGER,pair TEXT,
        counted INTEGER,win INTEGER,PRIMARY KEY(c,g,rev,u));
    CREATE INDEX IF NOT EXISTS season_match_day ON season_match(c,u,d);
    CREATE TABLE IF NOT EXISTS season_paid(c INTEGER,u TEXT,key TEXT,t INTEGER,want INTEGER,n INTEGER,PRIMARY KEY(c,u,key));
    CREATE TABLE IF NOT EXISTS season_cal(c INTEGER,u TEXT,d TEXT,idx INTEGER,step INTEGER,rub INTEGER,snow INTEGER,
        toy TEXT,charm INTEGER DEFAULT 0,t INTEGER,PRIMARY KEY(c,u,d));
    CREATE TABLE IF NOT EXISTS season_charm(c INTEGER,u TEXT,t INTEGER,used TEXT,PRIMARY KEY(c,u));
    CREATE TABLE IF NOT EXISTS season_tree(c INTEGER,u TEXT,d TEXT,n INTEGER,PRIMARY KEY(c,u,d));
    CREATE TABLE IF NOT EXISTS season_mark(c INTEGER,pct INTEGER,t INTEGER,at INTEGER,done INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(c,pct));
    CREATE TABLE IF NOT EXISTS season_task(c INTEGER,u TEXT,d TEXT,slot INTEGER,tier TEXT,code TEXT,target INTEGER,
        base INTEGER,t INTEGER,done INTEGER NOT NULL DEFAULT 0,rerolled INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(c,u,d,slot));
    CREATE TABLE IF NOT EXISTS season_pass(c INTEGER,u TEXT,level INTEGER,t INTEGER,PRIMARY KEY(c,u,level));
    CREATE TABLE IF NOT EXISTS season_boost(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,pct INTEGER,days INTEGER,scope TEXT,
        src TEXT,biz INTEGER,start INTEGER,until INTEGER,t INTEGER,key TEXT,UNIQUE(c,u,key));
    CREATE INDEX IF NOT EXISTS season_boost_biz ON season_boost(c,biz);
    CREATE TABLE IF NOT EXISTS season_toy(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,toy TEXT,rarity TEXT,src TEXT,t INTEGER,
        key TEXT,UNIQUE(c,u,key));
    CREATE TABLE IF NOT EXISTS season_owned(c INTEGER,u TEXT,item TEXT,t INTEGER,PRIMARY KEY(c,u,item));
    CREATE TABLE IF NOT EXISTS season_nonce(c INTEGER,u TEXT,nonce TEXT,t INTEGER,PRIMARY KEY(c,u,nonce));
    CREATE TABLE IF NOT EXISTS season_flag(c INTEGER,k TEXT,t INTEGER,PRIMARY KEY(c,k));
    CREATE TABLE IF NOT EXISTS season_happy(c INTEGER,at INTEGER,u TEXT,staked INTEGER NOT NULL DEFAULT 0,
        paid INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(c,at,u));
    CREATE TABLE IF NOT EXISTS season_trade(id INTEGER PRIMARY KEY,c INTEGER,kind TEXT,u TEXT,toy INTEGER,item TEXT,
        dest TEXT,want TEXT,price INTEGER,t INTEGER,status TEXT NOT NULL DEFAULT 'open',buyer TEXT,done INTEGER,fee INTEGER);
    CREATE INDEX IF NOT EXISTS season_trade_open ON season_trade(c,status);
    CREATE TABLE IF NOT EXISTS season_toylog(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,t INTEGER,act TEXT,detail TEXT);
    """)
    import bazaar
    import duel
    bazaar.schema(db)
    duel.schema(db)


# ---------------------------------------------------------------- frame

def started(db):
    """Unix time the season started, 0 before launch (or in a database without the season tables)."""
    try:
        return first(db, "SELECT v FROM season_meta WHERE k='start'")
    except sqlite3.OperationalError:
        return 0


def active(db, t):
    s = started(db)
    return bool(s) and s <= t <= END


def day(t):
    return bank.day(t)


def days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def money(n):
    return f'{n:,}'.replace(',', ' ') + ' ₽'


def flakes(n):
    return f'{n:,}'.replace(',', ' ') + ' ❄'


def name_of(db, c, u):
    return first(db, 'SELECT n FROM b11_user WHERE c=? AND u=?', c, u) or 'Игрок'


def post(db, c, text):
    """Group message through the usual queue, unless the group muted season posts."""
    if db.execute("SELECT 1 FROM club_quiet WHERE chat=? AND game='season'", (c,)).fetchone():
        return
    db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'home',key,? FROM rooms WHERE chat=?", (text[:3800], c))


def flag(db, c, k, t):
    """True the first time (c, k) is seen."""
    return bool(db.execute('INSERT OR IGNORE INTO season_flag VALUES(?,?,?)', (c, k, t)).rowcount)


def groups(db):
    try:
        return [c for c, in db.execute('SELECT c FROM economy37 WHERE c IN (SELECT chat FROM rooms) ORDER BY c')]
    except sqlite3.OperationalError:
        return []


def launch(db, t=None):
    """Start the season once, at the first boot with this code. Returns True when it started now."""
    t = int(time.time() if t is None else t)
    if started(db) or t > END:
        return False
    db.execute("INSERT INTO season_meta VALUES('start',?)", (t,))
    steps = len(ladder(db))
    for c in groups(db):
        if flag(db, c, 'start', t):
            post(db, c, '🎄 Новый год в P28 · сезон открыт до 8 января 23:59 МСК\n\n'
                        f'Каждый день открывай подарок календаря: {steps} ступеней, последняя даёт 40 000 ₽. '
                        'Играй за столами, выполняй задания дня и копи снежинки ❄ на бусты бизнеса и игрушки. '
                        'Улучшения фирм и филиалы на 30% дешевле до конца сезона. '
                        f'Общая ёлка клуба ждёт {GOAL} игрушек.\n'
                        'Все рубли сезона платит фонд клуба. Снежинки сгорят 8 января в 23:59.')
    return True


def boot(connect, t=None):
    from contextlib import closing
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if launch(db, t):
            print('Season | started', started(db), flush=True)


# ---------------------------------------------------------------- money from the fund

def scaled(n, fund):
    """A ruble reward after the fund floor: halved below 3 M, nothing below 2 M."""
    if fund < FLOOR_STOP:
        return 0
    if fund < FLOOR_HALF:
        return n // 2
    return n


def floor_state(fund):
    return 'stop' if fund < FLOOR_STOP else 'half' if fund < FLOOR_HALF else 'ok'


def pay_from_fund(db, c, u, amount, t, key, label, floor=True):
    """Pay up to amount rubles from the club fund to the player, once per key. Returns the rubles paid.
    The fund pays at most what it holds, after the floor rule; the key is used up even when it pays nothing."""
    if amount <= 0:
        return 0
    fund = bank.fund_total(db, c)
    n = max(0, min(scaled(amount, fund) if floor else amount, fund))
    if not db.execute('INSERT OR IGNORE INTO season_paid VALUES(?,?,?,?,?,?)', (c, u, key, t, amount, n)).rowcount:
        return 0
    if n:
        db.execute("INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?,?,?,'season',?,?)", (c, u, t, -n, label))
        bank.log(db, c, u, t, 'season', n, n, label)
        bank.collect_user(db, c, u, t)    # an overdue debt is paid first, like any income
    return n


# ---------------------------------------------------------------- snowflakes, experience, toys

def balance(db, c, u):
    return first(db, 'SELECT coalesce(sum(n),0) FROM season_snow WHERE c=? AND u=?', c, u)


def earned(db, c, u):
    return first(db, 'SELECT coalesce(sum(n),0) FROM season_snow WHERE c=? AND u=? AND n>0', c, u)


def snow(db, c, u, t, src, n, label, key=None, cap=None):
    """Add n snowflakes (at most cap from this source today). Returns what was added."""
    if n <= 0 or not active(db, t):
        return 0
    d = day(t)
    if cap is not None:
        got = first(db, 'SELECT coalesce(sum(n),0) FROM season_snow WHERE c=? AND u=? AND d=? AND src=?', c, u, d, src)
        n = min(n, cap - got)
        if n <= 0:
            return 0
    cur = db.execute('INSERT OR IGNORE INTO season_snow(c,u,t,d,src,n,label,key) VALUES(?,?,?,?,?,?,?,?)',
                     (c, u, t, d, src, n, label, key))
    return n if cur.rowcount else 0


def spend(db, c, u, t, n, label, key):
    need(balance(db, c, u) >= n, 'Не хватает снежинок')
    need(db.execute('INSERT OR IGNORE INTO season_snow(c,u,t,d,src,n,label,key) VALUES(?,?,?,?,?,?,?,?)',
                    (c, u, t, day(t), 'shop', -n, label, key)).rowcount, 'Покупка уже оформлена')


def xp(db, c, u, t, src, n, key):
    if n > 0 and active(db, t):
        db.execute('INSERT OR IGNORE INTO season_xp(c,u,t,src,n,key) VALUES(?,?,?,?,?,?)', (c, u, t, src, n, key))


def total_xp(db, c, u):
    """Experience of the pass: tasks, matches and tournaments, plus 1 for every 2 snowflakes earned."""
    return first(db, 'SELECT coalesce(sum(n),0) FROM season_xp WHERE c=? AND u=?', c, u) + earned(db, c, u) // 2


def roll(rare=False):
    """A random toy: 75% common, 22% rare, 3% legendary; rare=True draws only rare and legendary (22:3)."""
    if rare:
        x = secrets.randbelow(250)
        return RARE[x * 3 // 220] if x < 220 else LEGEND[(x - 220) // 15]
    x = secrets.randbelow(1000)
    if x < 750:
        return COMMON[x // 150]
    if x < 970:
        return RARE[(x - 750) * 3 // 220]
    return LEGEND[(x - 970) // 15]


def give_toy(db, c, u, t, src, key, toy=None, rare=False):
    """One toy for the collection, once per key. Returns the toy code or None."""
    toy = toy or roll(rare)
    cur = db.execute('INSERT OR IGNORE INTO season_toy(c,u,toy,rarity,src,t,key) VALUES(?,?,?,?,?,?,?)',
                     (c, u, toy, TOYS[toy][1], src, t, key))
    return toy if cur.rowcount else None


def toys(db, c, u):
    count = dict(db.execute('SELECT toy,count(*) FROM season_toy WHERE c=? AND u=? GROUP BY toy', (c, u)))
    return [dict(toy=k, name=v[0], rarity=v[1], count=count.get(k, 0)) for k, v in TOYS.items()]


# ---------------------------------------------------------------- events and daily tasks

def event(db, c, u, t, metric, n, g=None):
    """Something the daily tasks count. Today's tasks are made first, so the event counts for them."""
    if not active(db, t) or n <= 0:
        return
    make_tasks(db, c, u, t)
    db.execute('INSERT INTO season_ev(c,u,t,d,metric,n,g) VALUES(?,?,?,?,?,?,?)', (c, u, t, day(t), metric, n, g))
    check_tasks(db, c, u, t)


def has_firm(db, c, u):
    try:
        import business
        return any('revenue' in business.KINDS[k] for k, in db.execute(
            "SELECT b.kind FROM biz b JOIN biz_ownership s ON s.biz=b.id WHERE b.c=? AND s.u=? AND b.status='live'", (c, u)))
    except sqlite3.OperationalError:
        return False


def options(db, c, u, t, tier):
    import tourney
    out = []
    for code in TASKS[tier]:
        if code == 'tour2' and tourney.moment(t).hour >= tourney.CLOSE - 1:
            continue          # no tournament left today (fewer than an hour to play two matches)
        if code == 'biz' and not has_firm(db, c, u):
            continue
        out.append(code)
    return out


def last_event(db):
    return first(db, 'SELECT coalesce(max(id),0) FROM season_ev')


def make_tasks(db, c, u, t):
    d = day(t)
    if first(db, 'SELECT 1 FROM season_task WHERE c=? AND u=? AND d=?', c, u, d):
        return
    base = last_event(db)
    for slot, tier in enumerate(TIERS):
        pool = options(db, c, u, t, tier)
        code = pool[secrets.randbelow(len(pool))]
        db.execute('INSERT INTO season_task(c,u,d,slot,tier,code,target,base,t) VALUES(?,?,?,?,?,?,?,?,?)',
                   (c, u, d, slot, tier, code, TASKS[tier][code][2], base, t))


def progress(db, c, u, metric, base):
    if metric == 'games':
        return first(db, "SELECT count(distinct g) FROM season_ev WHERE c=? AND u=? AND metric='play' AND id>?", c, u, base)
    if ':' in metric:
        kind, g = metric.split(':')
        return first(db, 'SELECT coalesce(sum(n),0) FROM season_ev WHERE c=? AND u=? AND metric=? AND g=? AND id>?', c, u, kind, g, base)
    return first(db, 'SELECT coalesce(sum(n),0) FROM season_ev WHERE c=? AND u=? AND metric=? AND id>?', c, u, metric, base)


def check_tasks(db, c, u, t):
    d = day(t)
    for slot, tier, code, target, base in db.execute(
            'SELECT slot,tier,code,target,base FROM season_task WHERE c=? AND u=? AND d=? AND done=0 ORDER BY slot',
            (c, u, d)).fetchall():
        if progress(db, c, u, TASKS[tier][code][1], base) < target:
            continue
        if not db.execute('UPDATE season_task SET done=1 WHERE c=? AND u=? AND d=? AND slot=? AND done=0', (c, u, d, slot)).rowcount:
            continue
        key = f'task:{d}:{slot}'
        snow(db, c, u, t, 'task', TASK_SNOW[tier], 'Задание дня · ' + TASKS[tier][code][0], key)
        xp(db, c, u, t, 'task', TASK_XP, key)
        hang(db, c, u, t, TASK_TOYS)
    if first(db, 'SELECT count(*) FROM season_task WHERE c=? AND u=? AND d=? AND done=1', c, u, d) == len(TIERS):
        if snow(db, c, u, t, 'task', ALL_TASKS, 'Все три задания дня', f'tasks:{d}'):
            give_toy(db, c, u, t, 'tasks', f'tasks:{d}')


def task_list(db, c, u, t):
    d = day(t)
    rows = db.execute('SELECT slot,tier,code,target,base,done,rerolled FROM season_task WHERE c=? AND u=? AND d=? ORDER BY slot',
                      (c, u, d)).fetchall()
    rerolled = any(r[6] for r in rows)
    out = []
    for slot, tier, code, target, base, done, _ in rows:
        title, metric, _ = TASKS[tier][code]
        out.append(dict(slot=slot, tier=tier, code=code, title=title, target=target,
                        progress=min(target, progress(db, c, u, metric, base)), done=bool(done),
                        snow=TASK_SNOW[tier], xp=TASK_XP, toys=TASK_TOYS,
                        canReroll=not rerolled and not done and len(options(db, c, u, t, tier)) > 1))
    return dict(day=d, list=out, rerolled=rerolled, bonus=dict(snow=ALL_TASKS, toy=1),
                allDone=bool(out) and all(x['done'] for x in out), resets=bank.midnight(d) + DAY)


def reroll(db, c, u, t, slot):
    need(type(slot) is int and 0 <= slot < len(TIERS), 'Выбери задание')
    make_tasks(db, c, u, t)
    d = day(t)
    need(not first(db, 'SELECT 1 FROM season_task WHERE c=? AND u=? AND d=? AND rerolled=1', c, u, d),
         'Бесплатная замена сегодня уже использована')
    tier, code, done = db.execute('SELECT tier,code,done FROM season_task WHERE c=? AND u=? AND d=? AND slot=?',
                                  (c, u, d, slot)).fetchone()
    need(not done, 'Задание уже выполнено')
    pool = [x for x in options(db, c, u, t, tier) if x != code]
    need(pool, 'Другого задания этого уровня сегодня нет')
    new = pool[secrets.randbelow(len(pool))]
    db.execute('UPDATE season_task SET code=?,target=?,base=?,t=?,rerolled=1 WHERE c=? AND u=? AND d=? AND slot=?',
               (new, TASKS[tier][new][2], last_event(db), t, c, u, d, slot))
    return 'Новое задание · ' + TASKS[tier][new][0]


# ---------------------------------------------------------------- the club tree

def tree_total(db, c):
    return first(db, 'SELECT coalesce(sum(n),0) FROM season_tree WHERE c=?', c)


def hang(db, c, u, t, n):
    """Hang n toys on the club tree for the player, at most TREE_DAY_CAP a day. Returns what was hung."""
    if n <= 0 or not active(db, t):
        return 0
    d = day(t)
    n = min(n, TREE_DAY_CAP - first(db, 'SELECT coalesce(sum(n),0) FROM season_tree WHERE c=? AND u=? AND d=?', c, u, d))
    if n <= 0:
        return 0
    before = tree_total(db, c)
    db.execute('INSERT INTO season_tree VALUES(?,?,?,?) ON CONFLICT(c,u,d) DO UPDATE SET n=n+excluded.n', (c, u, d, n))
    for pct, mark in MARKS:
        if before < mark <= before + n:
            db.execute('INSERT OR IGNORE INTO season_mark(c,pct,t,at) VALUES(?,?,?,?)', (c, pct, t, mark_at(pct, t)))
    event(db, c, u, t, 'tree', n)
    return n


def mark_at(pct, t):
    """25%: start of the nearest Happy hour (21:00). 50%: midnight of the nearest tournament day."""
    import tourney
    m = tourney.moment(t)
    start = bank.midnight(day(t))
    if pct == 25:
        at = start + HAPPY_HOUR * 3600
        return at if t < at else at + DAY
    if pct == 50:
        return start if m.hour < tourney.CLOSE else start + DAY
    return None


def happy_at(db, c, t):
    """Start of the Happy hour that is on now, or 0."""
    return first(db, 'SELECT at FROM season_mark WHERE c=? AND pct=25 AND at<=? AND at+3600>?', c, t, t)


def tour_double(db, c, d):
    return bool(first(db, 'SELECT 1 FROM season_mark WHERE c=? AND pct=50 AND at=?', c, bank.midnight(d)))


def actives(db, c):
    """Active players of the season: opened the calendar gift on at least three different days."""
    return [u for u, in db.execute('SELECT u FROM season_cal WHERE c=? GROUP BY u HAVING count(distinct d)>=3 ORDER BY u', (c,))]


def contributors(db, c, limit=None):
    rows = [dict(u=u, name=name_of(db, c, u), n=n) for u, n in db.execute(
        'SELECT u,sum(n) FROM season_tree WHERE c=? GROUP BY u ORDER BY sum(n) DESC,u', (c,))]
    return rows[:limit] if limit else rows


def reward_mark(db, c, pct, t):
    """Pay one reached mark of the tree. Runs from tick, once."""
    if not db.execute('UPDATE season_mark SET done=1 WHERE c=? AND pct=? AND done=0', (c, pct)).rowcount:
        return
    at = first(db, 'SELECT at FROM season_mark WHERE c=? AND pct=?', c, pct)
    people = actives(db, c)
    if pct == 25:
        when = f'{day(at)[8:10]}.{day(at)[5:7]}'
        post(db, c, f'🎄 Ёлка клуба на 25%! «Счастливый час» в казино {when} с 21:00 до 22:00: '
                    f'{HAPPY_BACK}% проигрыша вернётся из фонда (до {money(HAPPY_CAP)}), снежинки за ставки ×2.')
    elif pct == 50:
        when = f'{day(at)[8:10]}.{day(at)[5:7]}'
        post(db, c, f'🎄 Ёлка клуба на 50%! Банк Турнира дня {when} удвоен: 90 000 ₽ вместо 45 000 ₽.')
    elif pct == 75:
        paid = 0
        for u in people:
            paid += pay_from_fund(db, c, u, TREE_75, t, 'tree75', 'Ёлка клуба · 75%')
            give_toy(db, c, u, t, 'tree', 'tree75')
        post(db, c, f'🎄 Ёлка клуба на 75%! Активные игроки ({len(people)}) получают по {money(TREE_75)} и игрушку'
                    + (f'. Из фонда выплачено {money(paid)}.' if paid else '.'))
    elif pct == 100:
        paid = 0
        for u in people:
            paid += pay_from_fund(db, c, u, TREE_100, t, 'tree100', 'Ёлка клуба · звезда')
            give_toy(db, c, u, t, 'tree', 'tree100', toy='star')
        top = contributors(db, c, 3)
        for (r, n) in zip(top, TOP3):
            snow(db, c, r['u'], t, 'tree', n, 'Ёлка клуба · вклад в тройке', 'tree100top')
        post(db, c, f'⭐ Звезда на ёлке! Активные игроки ({len(people)}) получают по {money(TREE_100)} и игрушку «Звезда», '
                    f'а доход всех бизнесов клуба +{TREE_BOOST}% до конца сезона. '
                    + ('Больше всех повесили: ' + ', '.join(f"{r['name']} {r['n']}" for r in top) + '.' if top else ''))


# ---------------------------------------------------------------- table matches, bets, business, tournament

def match(db, c, g, rev, players, winners, t=None):
    """A finished table match. Counts for snowflakes, the pass, the tree and the tasks under the anti-farm caps:
    12 matches a player a day, 4 a day for the same pair in a two-player game, wins only against people."""
    t = int(time.time() if t is None else t)
    if not active(db, t):
        return
    ps = list(dict.fromkeys(players))
    if len(ps) < 2:
        return
    d = day(t)
    pair = ','.join(sorted(ps)) if len(ps) == 2 else ''
    winners = set(winners or ())
    people = g != '21'                       # 21 is played against the dealer, not against the other players
    label = bank.LABELS.get(g, g)
    for u in ps:
        if first(db, 'SELECT 1 FROM season_match WHERE c=? AND g=? AND rev=? AND u=?', c, g, rev, u):
            continue
        ok = first(db, 'SELECT count(*) FROM season_match WHERE c=? AND u=? AND d=? AND counted=1', c, u, d) < MATCH_CAP
        if ok and pair:
            ok = first(db, 'SELECT count(*) FROM season_match WHERE c=? AND u=? AND d=? AND pair=? AND counted=1',
                       c, u, d, pair) < PAIR_CAP
        win = int(people and u in winners and len(winners & set(ps)) < len(ps))
        db.execute('INSERT INTO season_match VALUES(?,?,?,?,?,?,?,?,?)', (c, g, rev, u, d, t, pair, int(ok), win))
        if not ok:
            continue
        key = f'm:{g}:{rev}'
        snow(db, c, u, t, 'game', MATCH_SNOW, 'Партия · ' + label, key)
        if win:
            snow(db, c, u, t, 'game', WIN_SNOW, 'Победа · ' + label, f'w:{g}:{rev}')
        xp(db, c, u, t, 'game', MATCH_XP, key)
        hang(db, c, u, t, MATCH_TOYS)
        event(db, c, u, t, 'play', 1, g)
        if win:
            event(db, c, u, t, 'win', 1, g)


def won(db, c, g, rev, winners, stake, t=None):
    """After a Мешок or Снежная дуэль match: a winner whose match counted for the season (the anti-farm caps)
    finds a collection toy with a 15% chance, and a Мешок win at a stake from 2 500 ₽ counts for its task."""
    t = int(time.time() if t is None else t)
    if not active(db, t):
        return []
    got = []
    for u in dict.fromkeys(winners or ()):
        if not first(db, 'SELECT 1 FROM season_match WHERE c=? AND g=? AND rev=? AND u=? AND counted=1 AND win=1', c, g, rev, u):
            continue
        if g == 'bag' and stake >= BAG_BIG:
            event(db, c, u, t, 'bagwin', 1, g)
        if secrets.randbelow(100) < WIN_TOY:
            toy = give_toy(db, c, u, t, g, f'win:{g}:{rev}')
            if toy:
                got.append((u, toy))
    return got


def bet(db, c, u, t, stake, src):
    """A stake in the casino ('casino'), on football ('sport') or on a forecast ('markets')."""
    if stake <= 0 or not active(db, t):
        return
    happy = src == 'casino' and happy_at(db, c, t)
    event(db, c, u, t, 'happybet' if happy else 'bet', stake, src)
    if src == 'casino':
        event(db, c, u, t, 'casino', stake)
    elif stake >= 1000:
        event(db, c, u, t, 'bigbet', 1)
    d = day(t)
    normal = first(db, "SELECT coalesce(sum(n),0) FROM season_ev WHERE c=? AND u=? AND d=? AND metric='bet'", c, u, d)
    lucky = first(db, "SELECT coalesce(sum(n),0) FROM season_ev WHERE c=? AND u=? AND d=? AND metric='happybet'", c, u, d)
    got = first(db, "SELECT coalesce(sum(n),0) FROM season_snow WHERE c=? AND u=? AND d=? AND src='bet'", c, u, d)
    # Happy hour: casino stakes give double snowflakes, and the day's cap for bets doubles with them.
    snow(db, c, u, t, 'bet', (normal + 2 * lucky) // 1000 - got, 'Ставки · ❄ за каждую 1 000 ₽',
         f'bet:{d}:{got}', cap=BET_CAP * 2 if lucky else BET_CAP)
    toys_due = (normal + lucky) // BET_TOYS_RUB
    toys_got = first(db, "SELECT coalesce(sum(n),0) FROM season_ev WHERE c=? AND u=? AND d=? AND metric='bettoys'", c, u, d)
    if toys_due > toys_got:
        db.execute('INSERT INTO season_ev(c,u,t,d,metric,n) VALUES(?,?,?,?,?,?)', (c, u, t, d, 'bettoys', toys_due - toys_got))
        hang(db, c, u, t, toys_due - toys_got)


def casino_result(db, c, u, t, stake, pay):
    """A casino round ended. During the Happy hour its result counts for the cashback."""
    at = happy_at(db, c, t)
    if at and stake > 0:
        db.execute("""INSERT INTO season_happy VALUES(?,?,?,?,?) ON CONFLICT(c,at,u)
                      DO UPDATE SET staked=staked+excluded.staked,paid=paid+excluded.paid""", (c, at, u, stake, pay))


def kassa(db, c, u, t, n):
    """Business income paid to the player: 1 ❄ per 1 000 ₽ a day, at most KASSA_CAP."""
    if n <= 0 or not active(db, t):
        return
    d = day(t)
    db.execute('INSERT INTO season_ev(c,u,t,d,metric,n) VALUES(?,?,?,?,?,?)', (c, u, t, d, 'kassa', n))
    total = first(db, "SELECT coalesce(sum(n),0) FROM season_ev WHERE c=? AND u=? AND d=? AND metric='kassa'", c, u, d)
    got = first(db, "SELECT coalesce(sum(n),0) FROM season_snow WHERE c=? AND u=? AND d=? AND src='kassa'", c, u, d)
    due = min(KASSA_CAP, total // 1000) - got
    if due > 0:
        snow(db, c, u, t, 'kassa', due, 'Касса бизнеса', f'kassa:{d}:{got}', cap=KASSA_CAP)


def sale_on(db, t):
    return active(db, t)


def price(db, n, t):
    """Price of an upgrade or a branch: 30% off during the season sale."""
    return n * (100 - SALE) // 100 if sale_on(db, t) else n


def invest(db, c, parts, t):
    """Upgrade or branch paid during the sale: the task counts and 1 toy per 5 000 ₽ goes on the tree."""
    if not sale_on(db, t):
        return
    for u, n in parts.items():
        if n > 0:
            hang(db, c, u, t, n // SALE_TOYS_RUB)
            event(db, c, u, t, 'biz', 1)


def tour_match(db, c, players, t):
    """A tournament match that counted for Турнир дня."""
    for u in dict.fromkeys(players):
        event(db, c, u, t, 'tour', 1)


def tour_day(db, c, d, t, rows, paid):
    """Turnir dnya settled: participation and podium snowflakes, and the tree's double bank.
    Returns {uid: extra rubles paid from the fund}."""
    if not started(db):
        return {}
    eligible = [r for r in rows if r['eligible']]
    for r in rows:
        if r['matches'] >= TOUR_MIN:
            key = 'tour:' + d
            snow(db, c, r['u'], t, 'tour', TOUR_SNOW, 'Турнир дня · участие', key)
            xp(db, c, r['u'], t, 'tour', TOUR_XP, key)
            hang(db, c, r['u'], t, TOUR_TOYS)
    for r in eligible:
        if r['u'] in paid:
            place = 1 + sum(1 for x in eligible if x['total'] > r['total'])
            if place <= len(PODIUM):
                snow(db, c, r['u'], t, 'tour', PODIUM[place - 1], f'Турнир дня · {place} место', 'tourpod:' + d)
    extra = {}
    if tour_double(db, c, d):
        for u, n in paid.items():
            got = pay_from_fund(db, c, u, n, t, 'tour2:' + d, f'Турнир дня · {d[8:10]}.{d[5:7]} · ёлка удвоила банк')
            if got:
                extra[u] = got
    return extra


# ---------------------------------------------------------------- daily visit and the calendar

def visit(db, c, u, t):
    """First visit of the Moscow day (economy.visit): 20 ❄ and today's tasks."""
    if not active(db, t):
        return
    snow(db, c, u, t, 'visit', VISIT, 'Первый заход за день', 'visit:' + day(t))
    make_tasks(db, c, u, t)


def ladder(db):
    """Calendar steps from the start day to 8 January. With fewer than 14 days the ladder drops steps 2, 4, 6...
    (then 3, 5...), so that a player who never misses still reaches the 40 000 ₽ step on the last day."""
    s = started(db)
    length = days_between(day(s), LAST_DAY) + 1 if s else 14
    steps = list(range(1, 15))
    if length <= 1:
        steps = [14]
    elif length < 14:
        gone = set(DROP[:14 - length])
        steps = [x for x in steps if x not in gone]
    return [dict(step=x, rub=LADDER[x - 1][0], snow=LADDER[x - 1][1], rare=x in RARE_STEPS) for x in steps]


def charm_ready(db, c, u):
    return bool(first(db, 'SELECT 1 FROM season_charm WHERE c=? AND u=? AND used IS NULL', c, u))


def next_index(db, c, u, d):
    """(ladder index for day d, charm used) if the gift were opened on day d."""
    last = db.execute('SELECT d,idx FROM season_cal WHERE c=? AND u=? AND d<? ORDER BY d DESC LIMIT 1', (c, u, d)).fetchone()
    if not last:
        return 0, False
    gap = days_between(last[0], d)
    if gap == 1:
        return last[1] + 1, False
    if gap == 2 and charm_ready(db, c, u):
        return last[1] + 1, True          # the оберег forgives the miss: the ladder goes on with the next step
    return 0, False


def open_gift(db, c, u, t):
    need(active(db, t), 'Сезон закрыт')
    d = day(t)
    need(not first(db, 'SELECT 1 FROM season_cal WHERE c=? AND u=? AND d=?', c, u, d), 'Подарок дня уже открыт')
    idx, charm = next_index(db, c, u, d)
    steps = ladder(db)
    s = steps[min(idx, len(steps) - 1)]
    if charm:
        db.execute('UPDATE season_charm SET used=? WHERE c=? AND u=? AND used IS NULL', (d, c, u))
    label = f'Календарь · {d[8:10]}.{d[5:7]} · ступень {min(idx, len(steps) - 1) + 1}'
    rub = pay_from_fund(db, c, u, s['rub'], t, 'cal:' + d, label)
    n = snow(db, c, u, t, 'calendar', s['snow'], label, 'cal:' + d)
    toy = give_toy(db, c, u, t, 'calendar', 'cal:' + d, rare=s['rare'] and idx < len(steps))
    db.execute('INSERT INTO season_cal VALUES(?,?,?,?,?,?,?,?,?,?)', (c, u, d, idx, s['step'], rub, n, toy, int(charm), t))
    return dict(day=d, step=s['step'], index=idx, rub=rub, want=s['rub'], snow=n, toy=toy,
                toyName=TOYS[toy][0] if toy else None, charm=charm)


def calendar(db, c, u, t):
    d = day(t)
    steps = ladder(db)
    opened = [dict(day=x, index=i, step=s, rub=r, snow=n, toy=y, charm=bool(ch)) for x, i, s, r, n, y, ch in db.execute(
        'SELECT d,idx,step,rub,snow,toy,charm FROM season_cal WHERE c=? AND u=? ORDER BY d', (c, u))]
    today = next((x for x in opened if x['day'] == d), None)
    idx, charm = next_index(db, c, u, d)
    charm_row = db.execute('SELECT t,used FROM season_charm WHERE c=? AND u=?', (c, u)).fetchone()
    return dict(ladder=steps, today=d, opened=opened, canOpen=active(db, t) and not today,
                next=dict(index=min(idx, len(steps) - 1), step=steps[min(idx, len(steps) - 1)], charm=charm) if not today else None,
                current=today['index'] if today else idx, streak=streak(opened, d),
                charm=dict(owned=bool(charm_row), used=charm_row[1] if charm_row else None),
                days=len({x['day'] for x in opened}), activeNeeds=3, active=len({x['day'] for x in opened}) >= 3)


def streak(opened, d):
    """Days in a row up to today (or yesterday) with the gift opened; a gap forgiven by the оберег keeps it."""
    days = sorted(x['day'] for x in opened)
    charms = {x['day'] for x in opened if x['charm']}
    if not days or days_between(days[-1], d) > 1:
        return 0
    n = 1
    for a, b in zip(reversed(days[:-1]), reversed(days[1:])):
        gap = days_between(a, b)
        if gap == 1 or (gap == 2 and b in charms):
            n += 1
        else:
            break
    return n


# ---------------------------------------------------------------- pass

def level_of(points):
    return sum(1 for x in PASS if points >= x['xp'])


def pass_state(db, c, u):
    points = total_xp(db, c, u)
    lv = level_of(points)
    claimed = {x for x, in db.execute('SELECT level FROM season_pass WHERE c=? AND u=?', (c, u))}
    prev = PASS[lv - 1]['xp'] if lv else 0
    return dict(xp=points, level=lv, max=len(PASS), total=PASS[-1]['xp'],
                into=points - prev, need=PASS[lv]['cost'] if lv < len(PASS) else 0,
                levels=[dict(x, reached=x['level'] <= lv, claimed=x['level'] in claimed) for x in PASS],
                claimable=[x['level'] for x in PASS if x['level'] <= lv and x['level'] not in claimed])


def claim(db, c, u, t):
    need(active(db, t), 'Сезон закрыт')
    lv = level_of(total_xp(db, c, u))
    rub = boosts = 0
    got = []
    for x in PASS[:lv]:
        if not db.execute('INSERT OR IGNORE INTO season_pass VALUES(?,?,?,?)', (c, u, x['level'], t)).rowcount:
            continue
        got.append(x['level'])
        rub += pay_from_fund(db, c, u, x['rub'], t, f"pass:{x['level']}", f"Новогодний пропуск · уровень {x['level']}")
        if x['boost']:
            db.execute('INSERT OR IGNORE INTO season_boost(c,u,pct,days,scope,src,t,key) VALUES(?,?,?,?,?,?,?,?)',
                       (c, u, x['boost'], BOOST_DAYS, x['scope'], 'pass', t, f"pass:{x['level']}"))
            boosts += 1
    need(got, 'Новых наград пропуска нет')
    return f'Пропуск · уровни {got[0]}–{got[-1]}' if len(got) > 1 else f'Пропуск · уровень {got[0]}', rub, boosts


# ---------------------------------------------------------------- boosts

def firm(db, c, u, bid):
    import business
    need(type(bid) is int, 'Выбери фирму')
    if bid < 0:                     # a Ёлочный базар: boosts from the shop and the pass work there too
        import bazaar
        return bazaar.boost_target(db, c, u, -bid)
    b = business.row(db, bid)
    need(b and b['c'] == c and b['status'] == 'live', 'Фирма не найдена')
    need(u in business.holders(db, bid), 'Буст можно повесить только на фирму, где у тебя есть доля')
    need('revenue' in business.KINDS[b['kind']], 'Буст действует только на фирмы с дневной выручкой')
    return b


def busy(db, c, bid, t):
    return bool(first(db, 'SELECT 1 FROM season_boost WHERE c=? AND biz=? AND start<=? AND until>?', c, bid, t, t))


def activate(db, c, u, t, boost, bid=None):
    need(active(db, t), 'Бусты активируются до 8 января 23:59')
    need(type(boost) is int, 'Выбери буст')
    row = db.execute('SELECT scope,days,pct,start FROM season_boost WHERE id=? AND c=? AND u=?', (boost, c, u)).fetchone()
    need(row, 'Буст не найден')
    scope, days, pct, began = row
    need(began is None, 'Буст уже запущен')
    if scope == 'firm':
        firm(db, c, u, bid)
    else:
        bid = None
    db.execute('UPDATE season_boost SET start=?,until=?,biz=? WHERE id=? AND start IS NULL', (t, t + days * DAY, bid, boost))
    return f'Буст +{pct}% запущен на {days} дня'


def boost_pct(db, b, at, owners=()):
    """Strongest season boost on a firm's revenue for the day computed at 'at', in percent (0 when none).
    A firm boost, a mega-boost of any of its owners and the tree's +20% for all businesses: the strongest wins."""
    try:
        c = b['c']
        best = first(db, 'SELECT coalesce(max(pct),0) FROM season_boost WHERE c=? AND biz=? AND start<=? AND until>?',
                     c, b['id'], at, at)
        owners = list(owners)
        if owners:
            best = max(best, first(db, f"""SELECT coalesce(max(pct),0) FROM season_boost WHERE c=? AND scope='all'
                AND start<=? AND until>? AND u IN ({','.join('?' * len(owners))})""", c, at, at, *owners))
        if first(db, 'SELECT 1 FROM season_mark WHERE c=? AND pct=100 AND t<=?', c, at) and at <= END:
            best = max(best, TREE_BOOST)
        return best
    except sqlite3.OperationalError:
        return 0


def boosts(db, c, u, t):
    import business
    out = []
    for i, pct, days, scope, src, bid, start, until in db.execute(
            'SELECT id,pct,days,scope,src,biz,start,until FROM season_boost WHERE c=? AND u=? ORDER BY id', (c, u)):
        name = None
        if bid and bid < 0:
            import bazaar
            name = bazaar.stall_name(db, -bid)
        elif bid:
            b = business.row(db, bid)
            name = business.KINDS[b['kind']]['name'] if b else None
        state = 'ready' if start is None and t <= END else 'expired' if start is None else 'on' if until > t else 'done'
        out.append(dict(id=i, pct=pct, days=days, scope=scope, src=src, biz=bid, firm=name, start=start, until=until, state=state))
    return out


# ---------------------------------------------------------------- the shop

def offer(db, c, u, t):
    fund = bank.fund_total(db, c)
    debtor = bool(bank.overdue(db, c, u, t))
    have = {x for x, in db.execute('SELECT item FROM season_owned WHERE c=? AND u=?', (c, u))}
    charm = db.execute('SELECT 1 FROM season_charm WHERE c=? AND u=?', (c, u)).fetchone()
    out = []
    for k, it in SHOP.items():
        x = dict(id=k, **it)
        why = None
        if k == 'rub':
            x['gives'] = scaled(it['rub'], fund)
            if not x['gives']:
                why = 'Обмен закрыт: в фонде клуба меньше 2 млн ₽'
        elif k == 'charm' and charm:
            why = 'Оберег уже куплен'
        elif it.get('cosmetic') and k in have:
            why = 'Уже есть'
        if not why and debtor and k not in DEBTOR_OK:
            why = 'С просрочкой доступны только рубли и оберег'
        x.update(available=why is None and active(db, t), why=why, owned=k in have or (k == 'charm' and bool(charm)))
        out.append(x)
    return out


def buy(db, c, u, t, item, nonce, bid=None, n=1):
    need(active(db, t), 'Лавка закрыта')
    need(isinstance(item, str) and item in SHOP, 'Такого товара нет')
    need(isinstance(nonce, str) and re.fullmatch('[a-zA-Z0-9-]{8,80}', nonce), 'Открой лавку заново')
    if not db.execute('INSERT OR IGNORE INTO season_nonce VALUES(?,?,?,?)', (c, u, nonce, t)).rowcount:
        return 'Уже выполнено'
    it = SHOP[item]
    if item not in DEBTOR_OK:
        need(not bank.overdue(db, c, u, t), 'С просрочкой в лавке доступны только рубли и оберег')
    key = 'shop:' + nonce
    label = 'Лавка · ' + it['name']
    if item == 'rub':
        # The shop's stepper exchanges several lots of 100 ❄ at once.
        need(type(n) is int and 1 <= n <= 1000, 'Проверь количество')
        fund = bank.fund_total(db, c)
        rub = scaled(it['rub'], fund) * n
        need(rub > 0 and fund >= rub, 'Обмен закрыт: в фонде клуба меньше 2 млн ₽')
        spend(db, c, u, t, it['price'] * n, label + (f' · {flakes(it["price"] * n)}' if n > 1 else ''), key)
        pay_from_fund(db, c, u, rub, t, key, 'Лавка · снежинки на рубли', floor=False)
        return f'+{money(rub)} из фонда'
    if item == 'charm':
        need(not first(db, 'SELECT 1 FROM season_charm WHERE c=? AND u=?', c, u), 'Оберег уже куплен')
        spend(db, c, u, t, it['price'], label, key)
        db.execute('INSERT INTO season_charm(c,u,t) VALUES(?,?,?)', (c, u, t))
        return 'Оберег у тебя: один пропуск календаря будет прощён'
    if item == 'garland':
        b = firm(db, c, u, bid)
        need(not busy(db, c, bid, t), 'На этой фирме уже работает буст')
        spend(db, c, u, t, it['price'], label, key)
        db.execute('INSERT INTO season_boost(c,u,pct,days,scope,src,biz,start,until,t,key) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   (c, u, it['pct'], it['days'], 'firm', 'shop', bid, t, t + it['days'] * DAY, t, key))
        import business
        return f"«Гирлянда» +{it['pct']}% · {b['name'] if bid < 0 else business.KINDS[b['kind']]['name']} на {it['days']} дня"
    if item == 'chest':
        spend(db, c, u, t, it['price'], label, key)
        toy = give_toy(db, c, u, t, 'chest', key)
        event(db, c, u, t, 'chest', 1)
        return 'В сундучке: ' + TOYS[toy][0]
    need(not first(db, 'SELECT 1 FROM season_owned WHERE c=? AND u=? AND item=?', c, u, item), 'Уже есть')
    spend(db, c, u, t, it['price'], label, key)
    db.execute('INSERT INTO season_owned VALUES(?,?,?,?)', (c, u, item, t))
    return it['name'] + ' · твоё навсегда'


def owned(db, c, u):
    """Cosmetics bought in the season shop (they stay after the season)."""
    try:
        return [x for x, in db.execute('SELECT item FROM season_owned WHERE c=? AND u=? ORDER BY t', (c, u))]
    except sqlite3.OperationalError:
        return []


# ---------------------------------------------------------------- the toy collection (wave 2)

SET_RUB, FIRST_RUB, HALF_SNOW = 50_000, 25_000, 300
WORKSHOP = 3                 # duplicates for one toy of the next rarity
UP = {'common': 'rare', 'rare': 'legendary'}
BY_RARITY = {'common': COMMON, 'rare': RARE, 'legendary': LEGEND}
TRADE_FEE = 2                # percent of a sale price to the fund
TRADE_MIN, TRADE_MAX, TRADE_OPEN = 100, 1_000_000, 10
TITLES = {'keeper': 'Хранитель ёлки', 'king': 'Ёлочный король'}
SOURCES = [dict(src='calendar', title='Календарь', n='1 в день, на 7-й и 14-й ступени редкая или легендарная'),
           dict(src='tasks', title='Все три задания дня', n='1'),
           dict(src='tree', title='Ёлка клуба', n='1 на отметке 75%, «Звезда» на отметке 100%'),
           dict(src='win', title='Победа в Мешке или Дуэли', n='с шансом 15%'),
           dict(src='bazaar', title='Ёлочный базар', n='1 в день совладельцу с долей от 25%'),
           dict(src='chest', title='Сундучок в лавке', n='1 за 120 ❄')]


def reserved(db, c, u):
    """Ids of the player's toys that wait in an open trade offer."""
    return {i for i, in db.execute("SELECT toy FROM season_trade WHERE c=? AND u=? AND status='open'", (c, u))}


def toy_rows(db, c, u):
    """{kind: [toy ids, oldest first]}"""
    out = {k: [] for k in TOYS}
    for i, k in db.execute('SELECT id,toy FROM season_toy WHERE c=? AND u=? ORDER BY t,id', (c, u)):
        out.setdefault(k, []).append(i)
    return out


def spare(db, c, u):
    """{kind: copies that can go into the workshop}: free copies beyond the one that stays on the shelf."""
    rows, held = toy_rows(db, c, u), reserved(db, c, u)
    return {k: max(0, len([i for i in ids if i not in held]) - 1) for k, ids in rows.items()}


def toylog(db, c, u, t, act, detail):
    db.execute('INSERT INTO season_toylog(c,u,t,act,detail) VALUES(?,?,?,?,?)', (c, u, t, act, json.dumps(detail, ensure_ascii=False)))


def workshop(db, c, u, t, rarity='common', pick=None):
    """Three duplicates of one rarity become one random toy of the next rarity. pick: optional list of 3 kinds."""
    need(active(db, t), 'Мастерская закрыта')
    need(rarity in UP, 'Из легендарных ничего не собрать')
    free = spare(db, c, u)
    if pick is None:
        pick = []
        left = {k: free[k] for k in BY_RARITY[rarity]}
        while len(pick) < WORKSHOP and any(left.values()):
            k = max(sorted(left), key=lambda x: left[x])
            pick.append(k)
            left[k] -= 1
    need(isinstance(pick, list) and len(pick) == WORKSHOP and all(isinstance(k, str) and k in TOYS for k in pick),
         f'Нужно {WORKSHOP} повтора одной редкости')
    need(all(TOYS[k][1] == rarity for k in pick), f'Нужно {WORKSHOP} повтора одной редкости')
    for k in set(pick):
        need(free[k] >= pick.count(k), f'Не хватает повторов: {TOYS[k][0]}')
    rows, held = toy_rows(db, c, u), reserved(db, c, u)
    gone = []
    for k in set(pick):
        ids = [i for i in rows[k] if i not in held][1:]     # the oldest free copy stays on the shelf
        gone += ids[-pick.count(k):]
    db.execute(f"DELETE FROM season_toy WHERE c=? AND u=? AND id IN ({','.join('?' * len(gone))})", (c, u, *gone))
    up = UP[rarity]
    pool = BY_RARITY[up]
    toy = give_toy(db, c, u, t, 'workshop', 'work:' + secrets.token_hex(8), toy=pool[secrets.randbelow(len(pool))])
    toylog(db, c, u, t, 'workshop', dict(gave=pick, got=toy))
    return toy


def half(db, c, u, t):
    """All five common toys on the shelf: 300 ❄ once per season (the toys stay)."""
    need(active(db, t), 'Сезон закрыт')
    have = toy_rows(db, c, u)
    need(all(have[k] for k in COMMON), 'Нужны все 5 обычных игрушек')
    need(snow(db, c, u, t, 'collection', HALF_SNOW, 'Коллекция · все 5 обычных', 'half'), 'Награда за половину уже получена')
    return HALF_SNOW


def full_set(db, c, u, t):
    """All ten toys: 50 000 ₽ from the fund and the title «Хранитель ёлки»; the first collector in the club +25 000 ₽.
    Can be claimed until 8 January 23:59."""
    need(active(db, t), 'Награду за набор можно было забрать до 8 января 23:59')
    have = toy_rows(db, c, u)
    need(all(have[k] for k in TOYS), 'Собери все 10 игрушек')
    need(db.execute('INSERT OR IGNORE INTO season_owned VALUES(?,?,?,?)', (c, u, 'keeper', t)).rowcount, 'Награда за набор уже получена')
    rub = pay_from_fund(db, c, u, SET_RUB, t, 'set', 'Коллекция игрушек · полный набор')
    first_ = flag(db, c, 'firstset', t)
    extra = pay_from_fund(db, c, u, FIRST_RUB, t, 'setfirst', 'Коллекция игрушек · первый в клубе') if first_ else 0
    if first_:
        db.execute('INSERT OR IGNORE INTO season_flag VALUES(?,?,?)', (c, 'firstset:' + u, t))
        post(db, c, f'🎄 {name_of(db, c, u)} первым в клубе собрал(а) все 10 игрушек коллекции: '
                    f'титул «{TITLES["keeper"]}»' + (f' и {money(rub + extra)} из фонда.' if rub + extra else '.'))
    toylog(db, c, u, t, 'set', dict(rub=rub, first=extra))
    return rub, extra


def first_collector(db, c):
    return first(db, "SELECT substr(k,10) FROM season_flag WHERE c=? AND k LIKE 'firstset:%'", c) or None


def free_toy(db, c, u, kind):
    """Id of a copy of kind that is not waiting in another offer (the newest one), or 0."""
    held = reserved(db, c, u)
    ids = [i for i in toy_rows(db, c, u).get(kind, []) if i not in held]
    return ids[-1] if ids else 0


def member(db, c, u):
    return bool(first(db, 'SELECT 1 FROM b11_user WHERE c=? AND u=?', c, u))


def trade_create(db, c, u, t, a):
    """sell: {item, price, to?} a toy for rubles (to anyone, or to one player). swap: {item, want, to} one for one."""
    need(active(db, t), 'Обмен закрыт')
    kind = a.get('kind')
    item = a.get('item')
    need(kind in ('sell', 'swap'), 'Выбери продажу или обмен')
    need(isinstance(item, str) and item in TOYS, 'Выбери игрушку')
    need(first(db, "SELECT count(*) FROM season_trade WHERE c=? AND u=? AND status='open'", c, u) < TRADE_OPEN,
         f'Не больше {TRADE_OPEN} открытых предложений')
    toy = free_toy(db, c, u, item)
    need(toy, 'Этой игрушки нет на полке или она уже в другом предложении')
    dest = a.get('to')
    if dest is not None:
        dest = str(dest)
        need(dest != u and member(db, c, dest), 'Выбери игрока')
    if kind == 'sell':
        price = a.get('price')
        need(type(price) is int and TRADE_MIN <= price <= TRADE_MAX, f'Цена от {money(TRADE_MIN)} до {money(TRADE_MAX)}')
        tid = db.execute('INSERT INTO season_trade(c,kind,u,toy,item,dest,price,t) VALUES(?,?,?,?,?,?,?,?)',
                         (c, kind, u, toy, item, dest, price, t)).lastrowid
        return tid, f'«{TOYS[item][0]}» выставлена за {money(price)}'
    want = a.get('want')
    need(isinstance(want, str) and want in TOYS and want != item, 'Выбери, какую игрушку хочешь взамен')
    need(dest, 'Обмен предлагают конкретному игроку')
    tid = db.execute('INSERT INTO season_trade(c,kind,u,toy,item,dest,want,price,t) VALUES(?,?,?,?,?,?,?,0,?)',
                     (c, kind, u, toy, item, dest, want, t)).lastrowid
    return tid, f'Предложение отправлено: «{TOYS[item][0]}» за «{TOYS[want][0]}»'


def move_toy(db, c, toy, to, tid):
    db.execute("UPDATE season_toy SET u=?,key=key||'>t'||? WHERE id=? AND c=?", (to, tid, toy, c))


def trade_answer(db, c, u, t, tid, yes):
    need(type(tid) is int, 'Выбери предложение')
    row = db.execute("SELECT kind,u,toy,item,dest,want,price FROM season_trade WHERE id=? AND c=? AND status='open'", (tid, c)).fetchone()
    need(row, 'Предложение уже закрыто')
    kind, seller, toy, item, dest, want, price = row
    if not yes:
        need(u in (seller, dest), 'Это не твоё предложение')
        db.execute("UPDATE season_trade SET status=?,done=? WHERE id=?", ('cancel' if u == seller else 'declined', t, tid))
        return 'Предложение снято' if u == seller else 'Ты отказался(ась)'
    need(active(db, t), 'Обмен закрыт')
    need(u != seller, 'Это твоё предложение')
    need(dest in (None, u), 'Предложение адресовано другому игроку')
    need(first(db, 'SELECT 1 FROM season_toy WHERE id=? AND c=? AND u=?', toy, c, seller), 'У продавца уже нет этой игрушки')
    if kind == 'sell':
        bank.collect_user(db, c, u, t)       # an overdue debt is paid before any new spending
        need(first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u) >= price, 'В кошельке не хватает ' + money(price))
        fee = price * TRADE_FEE // 100
        bank.log(db, c, u, t, 'toy', price, -price, f'Коллекция · покупка «{TOYS[item][0]}»')
        bank.log(db, c, seller, t, 'toy', price - fee, price - fee, f'Коллекция · продажа «{TOYS[item][0]}» · комиссия {money(fee)}')
        bank.to_fund(db, c, seller, t, 'toy', fee, f'Коллекция · {TRADE_FEE}% с продажи игрушки')
        move_toy(db, c, toy, u, tid)
        db.execute("UPDATE season_trade SET status='done',buyer=?,done=?,fee=? WHERE id=?", (u, t, fee, tid))
        # Every other offer of the seller that waited on the same copy is closed by the reserve rule; none can.
        toylog(db, c, u, t, 'buy', dict(trade=tid, item=item, price=price))
        return f'«{TOYS[item][0]}» теперь твоя за {money(price)}'
    mine_ = free_toy(db, c, u, want)
    need(mine_, f'Для обмена нужна свободная «{TOYS[want][0]}»')
    move_toy(db, c, toy, u, tid)
    move_toy(db, c, mine_, seller, tid)
    db.execute("UPDATE season_trade SET status='done',buyer=?,done=?,fee=0 WHERE id=?", (u, t, tid))
    toylog(db, c, u, t, 'swap', dict(trade=tid, got=item, gave=want))
    return f'Обмен состоялся: «{TOYS[item][0]}» за «{TOYS[want][0]}»'


def trades(db, c, u):
    def one(i, kind, seller, item, dest, want, price, tt):
        return dict(id=i, kind=kind, seller=seller, sellerName=name_of(db, c, seller), item=item, itemName=TOYS[item][0],
                    rarity=TOYS[item][1], to=dest, toName=name_of(db, c, dest) if dest else None, want=want,
                    wantName=TOYS[want][0] if want else None, price=price, fee=price * TRADE_FEE // 100, t=tt,
                    mine=seller == u, haveIt=bool(toy_rows(db, c, u).get(item)),
                    canAccept=seller != u and dest in (None, u) and (kind == 'sell' or bool(free_toy(db, c, u, want))))
    rows = [one(*r) for r in db.execute(
        "SELECT id,kind,u,item,dest,want,price,t FROM season_trade WHERE c=? AND status='open' ORDER BY id DESC", (c,))]
    incoming = [r for r in rows if r['to'] == u]
    return dict(incoming=incoming, mine=[r for r in rows if r['mine']],
                market=[r for r in rows if not r['mine'] and r['to'] is None], fee=TRADE_FEE,
                min=TRADE_MIN, max=TRADE_MAX, limit=TRADE_OPEN, senders=sorted({r['sellerName'] for r in incoming}))


def collection(db, c, u, t):
    have = toy_rows(db, c, u)
    free = spare(db, c, u)
    held = reserved(db, c, u)
    kinds = [dict(toy=k, name=v[0], rarity=v[1], count=len(have[k]), spare=free[k],
                  reserved=len([i for i in have[k] if i in held])) for k, v in TOYS.items()]
    owned_ = sum(1 for x in kinds if x['count'])
    got_half = bool(first(db, "SELECT 1 FROM season_snow WHERE c=? AND u=? AND key='half'", c, u))
    got_set = bool(first(db, "SELECT 1 FROM season_owned WHERE c=? AND u=? AND item='keeper'", c, u))
    firster = first_collector(db, c)
    on = active(db, t)
    shop = {r: dict(spare=sum(free[k] for k in BY_RARITY[r]), need=WORKSHOP, gives=UP[r],
                    can=on and sum(free[k] for k in BY_RARITY[r]) >= WORKSHOP) for r in UP}
    return dict(kinds=kinds, have=owned_, total=len(TOYS), missing=[x['name'] for x in kinds if not x['count']],
                dupes=sum(max(0, x['count'] - 1) for x in kinds),
                odds=dict(common=75, rare=22, legendary=3), workshop=shop,
                half=dict(snow=HALF_SNOW, can=on and not got_half and all(have[k] for k in COMMON), claimed=got_half),
                set=dict(rub=SET_RUB, first=FIRST_RUB, title=TITLES['keeper'], until=END, claimed=got_set,
                         can=on and not got_set and owned_ == len(TOYS),
                         firstTaken=bool(firster), firstName=name_of(db, c, firster) if firster else None, firstMe=firster == u),
                trades=trades(db, c, u), sources=SOURCES, titles=[TITLES[k] for k in ('keeper', 'king') if k in owned(db, c, u)])


def collection_api(db, c, u, t, a):
    do = a.get('do')
    if do == 'workshop':
        toy = workshop(db, c, u, t, a.get('rarity', 'common'), a.get('pick'))
        return f'Мастерская: «{TOYS[toy][0]}»'
    if do == 'half':
        return f'Коллекция · +{flakes(half(db, c, u, t))}'
    if do == 'set':
        rub, extra = full_set(db, c, u, t)
        return f'Титул «{TITLES["keeper"]}»' + (f' · +{money(rub + extra)}' if rub + extra else '') + (' · первый в клубе!' if extra else '')
    if do in ('sell', 'swap'):
        return trade_create(db, c, u, t, dict(a, kind=do))[1]
    if do in ('accept', 'decline', 'cancel'):
        return trade_answer(db, c, u, t, a.get('id'), do == 'accept')
    raise ValueError('Неизвестное действие')


# ---------------------------------------------------------------- scheduler

def tick(db, t=None):
    """Every 30 s from server.extras10: fund floor posts, tree rewards, Happy hour cashback, burn warnings, the end."""
    t = int(time.time() if t is None else t)
    s = started(db)
    if not s:
        return
    clubs = set(groups(db)) | {c for c, in db.execute('SELECT c FROM season_mark UNION SELECT c FROM season_snow')}
    for c in sorted(clubs):
        if t <= END:
            state = floor_state(bank.fund_total(db, c))
            if state == 'half' and flag(db, c, 'floor:half', t):
                post(db, c, '❄ Фонд клуба ниже 3 млн ₽: рублёвые награды сезона уменьшены вдвое. Снежинки и игрушки падают как прежде.')
            if state == 'stop' and flag(db, c, 'floor:stop', t):
                post(db, c, '❄ Фонд клуба ниже 2 млн ₽: рублёвые награды сезона остановлены. Снежинки и игрушки падают как прежде.')
            d = day(t)
            if d in ('2027-01-07', LAST_DAY) and tourney_hour(t) >= 12 and flag(db, c, 'warn:' + d, t):
                left = END + 1 - t
                rich = db.execute("""SELECT u,sum(n) FROM season_snow WHERE c=? GROUP BY u HAVING sum(n)>0
                                     ORDER BY sum(n) DESC LIMIT 3""", (c,)).fetchall()
                post(db, c, f'❄ До сгорания снежинок {left // 3600} ч {left % 3600 // 60} мин: 8 января в 23:59 весь остаток обнулится. '
                            'Потрать их в Новогодней лавке на бусты, сундучки или рубли.'
                            + ('\nБольше всего у: ' + ', '.join(f'{name_of(db, c, u)} {flakes(n)}' for u, n in rich) if rich else ''))
        for pct, in db.execute('SELECT pct FROM season_mark WHERE c=? AND done=0 ORDER BY pct', (c,)).fetchall():
            reward_mark(db, c, pct, t)
        at = first(db, 'SELECT at FROM season_mark WHERE c=? AND pct=25', c)
        if at and t >= at + 3600 and flag(db, c, f'happy:{at}', t):
            settle_happy(db, c, at, t)
        import bazaar
        import duel
        bazaar.tick(db, c, t)       # Ёлочный базар: pools, daily profit, the buyout on 8 January 23:59
        duel.tick(db, c, t)         # Снежная дуэль: expired challenges, rounds that ran out
        if t > END and flag(db, c, 'burn', t):
            burn(db, c, t)


def tourney_hour(t):
    import tourney
    return tourney.moment(t).hour


def settle_happy(db, c, at, t):
    ok = set(actives(db, c))
    total = 0
    for u, staked, paid in db.execute('SELECT u,staked,paid FROM season_happy WHERE c=? AND at=? ORDER BY u', (c, at)).fetchall():
        loss = staked - paid
        if u in ok and loss > 0:
            total += pay_from_fund(db, c, u, min(HAPPY_CAP, loss * HAPPY_BACK // 100), t, f'happy:{at}',
                                   '«Счастливый час» · возврат 20% проигрыша')
    return total


def burn(db, c, t):
    """End of the season: every snowflake left burns, unused boosts can no longer be started."""
    burned = 0
    for u, n in db.execute('SELECT u,sum(n) FROM season_snow WHERE c=? GROUP BY u HAVING sum(n)>0', (c,)).fetchall():
        db.execute('INSERT OR IGNORE INTO season_snow(c,u,t,d,src,n,label,key) VALUES(?,?,?,?,?,?,?,?)',
                   (c, u, t, day(t), 'burn', -n, 'Сезон закончился · снежинки сгорели', 'burn'))
        burned += n
    post(db, c, '🎄 Новогодний сезон P28 закончился. Снежинки сгорели, распродажа завершена. '
                'Игрушки и купленная косметика остаются у вас, запущенные бусты дорабатывают свои дни.')
    return burned


# ---------------------------------------------------------------- views and the API

def brief(db, c, u, t):
    """Compact block for the home screen card."""
    s = started(db)
    if not s:
        return None
    on = active(db, t)
    opened = bool(first(db, 'SELECT 1 FROM season_cal WHERE c=? AND u=? AND d=?', c, u, day(t)))
    total = tree_total(db, c)
    return dict(active=on, start=s, end=END, snow=balance(db, c, u), canOpen=on and not opened, opened=opened,
                gift=gift_preview(db, c, u, t, opened),
                tree=dict(toys=total, goal=GOAL, pct=min(100, total * 100 // GOAL)),
                sale=dict(on=sale_on(db, t), pct=SALE, ends=END), burnIn=END + 1 - t if on and END - t < 2 * DAY else None,
                tasksDone=first(db, 'SELECT count(*) FROM season_task WHERE c=? AND u=? AND d=? AND done=1', c, u, day(t)),
                tasks=len(TIERS))


def gift_preview(db, c, u, t, opened):
    """Step of today's gift for the home card, or tomorrow's once today's is open (the ladder goes on)."""
    steps = ladder(db)
    d = day(t)
    if opened:
        idx = first(db, 'SELECT idx FROM season_cal WHERE c=? AND u=? AND d=?', c, u, d) + 1
    else:
        idx = next_index(db, c, u, d)[0]
    x = steps[min(idx, len(steps) - 1)]
    return dict(step=x['step'], rub=x['rub'], snow=x['snow'], rare=x['rare'], tomorrow=bool(opened))


def firms(db, c, u, t):
    """Firms with a daily revenue where the player holds a share: where a season boost can go."""
    import business, city
    out = []
    for bid, kind, level in db.execute("SELECT b.id,b.kind,b.level FROM biz b JOIN biz_ownership s ON s.biz=b.id "
                                       "WHERE b.c=? AND s.u=? AND b.status='live' ORDER BY b.id", (c, u)).fetchall():
        if 'revenue' not in business.KINDS[kind]:
            continue
        brand = city.plan(db, bid, kind)['brand']
        out.append(dict(id=bid, kind=kind, level=level, name=(brand or business.KINDS[kind]['name']) + f' №{bid}',
                        boost=first(db, 'SELECT coalesce(max(pct),0) FROM season_boost WHERE c=? AND biz=? AND start<=? AND until>?',
                                    c, bid, t, t)))
    return out


def tree(db, c, u, t):
    total = tree_total(db, c)
    reached = dict(db.execute('SELECT pct,at FROM season_mark WHERE c=?', (c,)))
    me = first(db, 'SELECT coalesce(sum(n),0) FROM season_tree WHERE c=? AND u=? AND d=?', c, u, day(t))
    rewards = {25: f'«Счастливый час» в казино 21:00–22:00: {HAPPY_BACK}% проигрыша назад (до {money(HAPPY_CAP)}), ❄ за ставки ×2',
               50: 'Банк ближайшего Турнира дня ×2: 90 000 ₽',
               75: f'По {money(TREE_75)} и игрушке каждому активному',
               100: f'По {money(TREE_100)} и «Звезде» каждому активному, бизнесы клуба +{TREE_BOOST}% до конца сезона, тройке лидеров 300/200/100 ❄'}
    return dict(toys=total, goal=GOAL, pct=min(100, total * 100 // GOAL), today=me, cap=TREE_DAY_CAP,
                marks=[dict(pct=p, need=n, reached=p in reached, at=reached.get(p), reward=rewards[p]) for p, n in MARKS],
                contributors=contributors(db, c), happy=dict(at=reached.get(25), until=reached[25] + 3600) if reached.get(25) else None,
                tourDouble=day(reached[50]) if reached.get(50) else None, boost=TREE_BOOST if 100 in reached else 0)


def state(db, c, u, t):
    s = started(db)
    if not s:
        return dict(season=None)
    fund = bank.fund_total(db, c)
    on = active(db, t)
    out = dict(
        active=on, start=s, end=END, now=t, burnIn=END + 1 - t if on else 0,
        snow=balance(db, c, u), earned=earned(db, c, u),
        fund=dict(state=floor_state(fund), half=FLOOR_HALF, stop=FLOOR_STOP),
        calendar=calendar(db, c, u, t), tree=tree(db, c, u, t), tasks=task_list(db, c, u, t),
        shop=offer(db, c, u, t), boosts=boosts(db, c, u, t),
        sale=dict(on=sale_on(db, t), pct=SALE, ends=END), toys=toys(db, c, u), owned=owned(db, c, u), firms=firms(db, c, u, t),
        caps=dict(matches=MATCH_CAP, pair=PAIR_CAP, bets=BET_CAP, kassa=KASSA_CAP, tree=TREE_DAY_CAP),
        today=dict(snow=first(db, 'SELECT coalesce(sum(n),0) FROM season_snow WHERE c=? AND u=? AND d=? AND n>0', c, u, day(t)),
                   matches=first(db, 'SELECT count(*) FROM season_match WHERE c=? AND u=? AND d=? AND counted=1', c, u, day(t))),
        toyNames={k: dict(name=v[0], rarity=v[1]) for k, v in TOYS.items()})
    out['pass'] = pass_state(db, c, u)
    import bazaar
    out['collection'] = collection(db, c, u, t)
    out['bazaar'] = bazaar.view(db, c, u, t)
    out['titles'] = [TITLES[k] for k in ('keeper', 'king') if k in out['owned']]
    return dict(season=out)


def missions(db, c, u, t):
    """Season block of the wallet's «Задания» page: today's tasks next to the regular daily awards."""
    s = started(db)
    if not s or not active(db, t):
        return None
    make_tasks(db, c, u, t)
    return dict(snow=balance(db, c, u), tasks=task_list(db, c, u, t), end=END)


ACTS = ('view', 'open', 'reroll', 'claim', 'buy', 'boost', 'collection', 'bazaar')


def api(db, c, u, a, t):
    """op 'season' of /table (home): act view|open|reroll|claim|buy|boost."""
    act = a.get('act', 'view')
    need(act in ACTS, 'Неизвестное действие')
    receipt = None
    if act != 'view':
        need(active(db, t), 'Сезон закрыт')
    if active(db, t):
        make_tasks(db, c, u, t)
    if act == 'open':
        g = open_gift(db, c, u, t)
        receipt = f"Подарок дня: +{money(g['rub'])}, +{flakes(g['snow'])}" + (f", игрушка «{g['toyName']}»" if g['toy'] else '')
        if g['rub'] < g['want']:
            receipt += f" (фонд клуба выплатил {money(g['rub'])} из {money(g['want'])})"
        out = state(db, c, u, t)
        out['gift'] = g
        out['receipt'] = receipt
        return out
    if act == 'reroll':
        receipt = reroll(db, c, u, t, a.get('slot'))
    elif act == 'claim':
        title, rub, n = claim(db, c, u, t)
        receipt = title + (f' · +{money(rub)}' if rub else '') + (f' · бустов {n}' if n else '')
    elif act == 'buy':
        receipt = buy(db, c, u, t, a.get('item'), a.get('nonce'), a.get('biz'), a.get('n', 1))
    elif act == 'boost':
        receipt = activate(db, c, u, t, a.get('id'), a.get('biz'))
    elif act == 'collection':
        receipt = collection_api(db, c, u, t, a)
    elif act == 'bazaar':
        import bazaar
        receipt = bazaar.api(db, c, u, t, a)
    out = state(db, c, u, t)
    if receipt:
        out['receipt'] = receipt
    return out
