"""P28 Markets: prediction markets for play rubles.

Two kinds of markets:
* Polymarket markets. The top 20 by 24h volume load on their own; an admin can pin more.
  A bet is taken at fixed odds from the Polymarket price and settles when Polymarket resolves.
* Group markets. Any member asks a question; bets go into a pool that the winners split
  (parimutuel). The author resolves the market. If the author bets too, the group decides the
  outcome by vote instead: QUORUM votes for one option settle it, otherwise the leader after VOTE_HOURS.

Money moves only through the bank ledger (safe), like football and the casino.
"""
import gzip
import json
import os
import re
import time
from contextlib import closing
from datetime import datetime
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

import bank

API = os.environ.get('POLYMARKET_API', 'https://gamma-api.polymarket.com').rstrip('/')
TOP = 100
PER_CAT = 30             # no topic takes more than this many places in the list
TRANSLATE_PER_CYCLE = 120
MARGIN = 0.05            # club edge on Polymarket odds
MIN_P, MAX_P = 0.03, 0.97
MIN_STAKE = 100
MAX_STAKE = 1_000_000
HOURS = [1, 3, 6, 12, 24, 72, 168]
CYCLE = 180
QUORUM = 3             # votes that settle a group market once its author has a stake
VOTE_HOURS = 24
STALE = 900              # a price older than this is not bet on
YES = {'Yes': 'Да', 'No': 'Нет', 'Over': 'Больше', 'Under': 'Меньше', 'Up': 'Вверх', 'Down': 'Вниз', 'Draw': 'Ничья', 'Tie': 'Ничья'}

# Topics. Polymarket tags first, then words in the question.
CATS = {'ru': 'Россия', 'sport': 'Спорт', 'politics': 'Политика', 'economy': 'Экономика', 'fun': 'Интересное'}
RU_WORDS = ('russia', 'putin', 'kremlin', 'moscow', 'ukrain', 'zelensk', 'kyiv', 'kiev', 'crimea', 'donbas', 'donetsk', 'lavrov',
            'medvedev', 'belarus', 'lukashenko', 'navalny', 'gazprom', 'ruble', 'kursk', 'zaporizh', 'kherson')
SPORT_TAGS = ('sport', 'soccer', 'football', 'nba', 'nfl', 'nhl', 'mlb', 'ufc', 'mma', 'boxing', 'tennis', 'f1', 'formula', 'golf',
              'cricket', 'esport', 'chess', 'olympic', 'champions-league', 'epl', 'premier-league', 'la-liga', 'serie-a', 'bundesliga',
              'basketball', 'baseball', 'hockey', 'cs2', 'dota', 'league-of-legends', 'ncaa', 'world-cup', 'uefa', 'fifa')
SPORT_WORDS = (' vs. ', ' vs ', 'super bowl', 'world cup', 'champions league', 'premier league', 'grand slam', 'ballon d', 'stanley cup',
               'nba finals', 'grand prix', 'wimbledon', 'olympic', 'mvp', 'ufc ', 'fight', 'knockout', 'relegat')
ECON_TAGS = ('econom', 'financ', 'crypto', 'bitcoin', 'ethereum', 'solana', 'fed', 'stock', 'business', 'earnings', 'inflation',
             'tariff', 'commodit', 'ipo', 'interest-rate', 'markets', 'big-tech')
ECON_WORDS = ('fed ', 'interest rate', 'inflation', 'cpi', 'gdp', 'recession', 'bitcoin', 'btc', 'ethereum', 'eth ', 'solana', 'price of',
              'stock', 's&p', 'nasdaq', 'dow ', 'tariff', 'oil', 'gold', 'ipo', 'market cap', 'unemployment', 'jobs report', '$')
POL_TAGS = ('politic', 'election', 'geopolit', 'world', 'trump', 'congress', 'senate', 'middle-east', 'israel', 'iran', 'china',
            'europe', 'government', 'courts', 'scotus', 'nato', 'war')
POL_WORDS = ('election', 'president', 'prime minister', 'senate', 'congress', 'parliament', 'trump', 'vance', 'democrat', 'republican',
             'minister', 'ceasefire', 'invade', 'war ', 'nato', 'israel', 'iran', 'china', 'taiwan', 'gaza', 'supreme court', 'impeach',
             'nominee', 'chancellor', 'pope', 'government', 'shutdown', 'leader')


def classify(text, tags):
    """Topic of a market from its event tags and question."""
    s = ' ' + text.lower() + ' '
    tags = ' '.join(tags).lower()
    if any(w in s or w in tags for w in RU_WORDS):
        return 'ru'
    if any(w in tags for w in SPORT_TAGS) or any(w in s for w in SPORT_WORDS):
        return 'sport'
    if any(w in tags for w in ECON_TAGS) or any(w in s for w in ECON_WORDS):
        return 'economy'
    if any(w in tags for w in POL_TAGS) or any(w in s for w in POL_WORDS):
        return 'politics'
    return 'fun'


class Reject(Exception):
    def __init__(self, msg, **extra):
        super().__init__(msg)
        self.extra = extra


def check(ok, msg):
    if not ok:
        raise Reject(msg)


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS pm_poly(id TEXT PRIMARY KEY,slug TEXT,event TEXT,q TEXT,outcomes TEXT,prices TEXT,ends INTEGER,
        vol REAL DEFAULT 0,image TEXT DEFAULT '',status TEXT DEFAULT 'open',result INTEGER,top INTEGER,seen INTEGER DEFAULT 0,
        closed INTEGER DEFAULT 0,history TEXT DEFAULT '[]');
    CREATE TABLE IF NOT EXISTS pm_pin(c INTEGER,id TEXT,title TEXT,by TEXT,t INTEGER,PRIMARY KEY(c,id));
    CREATE TABLE IF NOT EXISTS pm_own(id INTEGER PRIMARY KEY,c INTEGER,author TEXT,aname TEXT,q TEXT,options TEXT,ends INTEGER,
        status TEXT DEFAULT 'open',result INTEGER,t INTEGER,done INTEGER);
    CREATE TABLE IF NOT EXISTS pm_bet(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,n TEXT,kind TEXT,m TEXT,side INTEGER,stake INTEGER,
        odds REAL,t INTEGER,pay INTEGER,done INTEGER,nonce TEXT,UNIQUE(c,u,nonce));
    CREATE TABLE IF NOT EXISTS pm_vote(m INTEGER,u TEXT,n TEXT,side INTEGER,t INTEGER,PRIMARY KEY(m,u));
    CREATE INDEX IF NOT EXISTS pm_open ON pm_bet(kind,m,pay);
    CREATE INDEX IF NOT EXISTS pm_mine ON pm_bet(c,u,id);
    """)
    have = {r[1] for r in db.execute('PRAGMA table_info(pm_poly)')}
    for col, kind in (('cat', "TEXT DEFAULT 'fun'"), ('q_ru', 'TEXT'), ('move', 'REAL DEFAULT 0'), ('etitle', "TEXT DEFAULT ''")):
        if col not in have:
            db.execute(f'ALTER TABLE pm_poly ADD COLUMN {col} {kind}')
    have = {r[1] for r in db.execute('PRAGMA table_info(pm_own)')}
    for col in ('vote', 'asked'):
        if col not in have:
            db.execute(f'ALTER TABLE pm_own ADD COLUMN {col} INTEGER DEFAULT 0')


def admins():
    return {x for x in re.split(r'[\s,;]+', os.environ.get('ADMIN_IDS', '')) if x.isdigit()}


# ---------- Polymarket feed ----------

def fetch(path, **params):
    url = API + path + ('?' + urlencode(params) if params else '')
    # Gamma serves /events pages above 50 items gzip-only (406 without this header).
    req = Request(url, headers={'User-Agent': 'p28-club/1.0', 'Accept': 'application/json', 'Accept-Encoding': 'gzip'})
    with urlopen(req, timeout=20) as r:
        data = r.read()
        if r.headers.get('Content-Encoding') == 'gzip' or data[:2] == b'\x1f\x8b':
            data = gzip.decompress(data)
    return json.loads(data)


def _list(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return []
    return v if isinstance(v, list) else []


def _time(v):
    if not v:
        return 0
    try:
        return int(datetime.fromisoformat(str(v).replace('Z', '+00:00')).timestamp())
    except ValueError:
        return 0


def parse(m, event=None):
    """One Gamma market as a row, or None if it is not a market we can show. event: the Gamma event it came in."""
    try:
        outcomes = [str(x) for x in _list(m.get('outcomes'))]
        prices = [float(x) for x in _list(m.get('outcomePrices'))]
    except (TypeError, ValueError):
        return None
    if not m.get('id') or not m.get('question') or len(outcomes) < 2 or len(outcomes) != len(prices):
        return None
    event = event or (m.get('events') or [{}])[0] or {}
    tags = [str(x.get('slug') or x.get('label') or '') for x in event.get('tags') or [] if isinstance(x, dict)]
    etitle = str(event.get('title') or '')[:200]
    question = str(m['question'])
    if etitle and re.match(r'will the (match|game|fight) ', question, re.I):
        question = etitle + ' — ' + question  # "Will the match end in a draw?" needs the match
    try:
        move = float(m.get('oneDayPriceChange') or 0)
    except (TypeError, ValueError):
        move = 0.0
    return dict(id=str(m['id']), slug=str(m.get('slug') or ''), event=str(event.get('id') or m.get('slug') or m['id']), tags=tags,
                cat=classify(question + ' ' + etitle, tags), move=move, etitle=etitle,
                q=question[:300], outcomes=outcomes, prices=prices, ends=_time(m.get('endDate')),
                vol=float(m.get('volume24hr') or 0), image=str(m.get('icon') or m.get('image') or '')[:500],
                closed=bool(m.get('closed')) or m.get('acceptingOrders') is False,
                resolved=bool(m.get('closed')) and (str(m.get('umaResolutionStatus') or '') == 'resolved' or max(prices) >= 0.98))


def store(db, x, now, top=None):
    old = db.execute('SELECT prices,history,status FROM pm_poly WHERE id=?', (x['id'],)).fetchone()
    history = json.loads(old[1]) if old else []
    if not history or history[-1][1] != x['prices'][0]:
        history = (history + [[int(now), x['prices'][0]]])[-96:]
    status = old[2] if old else 'open'
    if status == 'open' and x['closed']:
        status = 'closed'
    if status in ('open', 'closed') and x['resolved']:
        status = 'void' if max(x['prices']) < 0.98 else 'resolved'
    if status == 'closed' and not x['closed']:
        status = 'open'
    result = x['prices'].index(max(x['prices'])) if status == 'resolved' else None
    db.execute("""INSERT INTO pm_poly(id,slug,event,q,outcomes,prices,ends,vol,image,status,result,top,seen,closed,history,cat,move,etitle)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET slug=excluded.slug,event=excluded.event,
        q_ru=CASE WHEN pm_poly.q=excluded.q THEN pm_poly.q_ru END,q=excluded.q,cat=excluded.cat,move=excluded.move,
        etitle=CASE WHEN excluded.etitle<>'' THEN excluded.etitle ELSE pm_poly.etitle END,
        outcomes=excluded.outcomes,prices=excluded.prices,ends=excluded.ends,vol=excluded.vol,image=excluded.image,status=excluded.status,
        result=excluded.result,top=coalesce(excluded.top,pm_poly.top),seen=excluded.seen,closed=excluded.closed,history=excluded.history""",
               (x['id'], x['slug'], x['event'], x['q'], json.dumps(x['outcomes'], ensure_ascii=False), json.dumps(x['prices']), x['ends'],
                x['vol'], x['image'], status, result, top, int(now), int(x['closed']), json.dumps(history), x['cat'], x['move'], x['etitle']))


# Tags that say nothing about which series a market belongs to.
GENERIC = {'sports', 'games', 'soccer', 'basketball', 'politics', 'world', 'geopolitics', 'economy', 'finance', 'macro', 'pop-culture',
           'crypto', 'crypto-prices', 'recurring', 'weekly', 'daily', 'monthly', 'yearly', 'hit-price', 'multi-strikes', 'trump',
           'united-states', 'tech', 'business', 'movies', 'box-office', 'ai', 'elections', 'global-elections', 'world-elections', 'earn-4', 'featured', 'breaking-news'}
# Side markets of a match (handicaps, totals, exact scores, single maps) need the match to make sense: keep the main line only.
SIDE = re.compile(r'^(spread|map handicap|handicap|exact score|total|1h|2h|first half|both teams)\b|o/u|\b(game|map|set) \d+ winner|any other score', re.I)
FAMILY_CAP, RU_CAP, TOP_P = 3, 20, 0.05
# Tier-2 esports and ITF tennis trade a lot but mean little to the group.
SMALL_CAP = {'esports': 2, 'tennis': 2}


def family(x):
    """The series a market belongs to (a league, a coin, a film), so one of them cannot fill the list."""
    tags = [t.lower() for t in x.get('tags') or []]
    if 'esports' in tags:
        return 'esports'
    for t in tags:
        if t not in GENERIC and not t.startswith('rewards'):
            return t
    return x['event']


def pick_top(rows):
    """Up to TOP open markets in volume order. Skipped: side markets of a match, daily crypto ladders and near-certain outcomes.
    At most two per event, FAMILY_CAP per series, PER_CAT per topic; Russia-related markets always get up to RU_CAP places."""
    out, per, cats, fam, spare = [], {}, {}, {}, []
    for x in sorted(rows, key=lambda x: -x['vol']):
        tags = {t.lower() for t in x.get('tags') or []}
        p = x['prices']
        lively = min(p) >= TOP_P if len(p) == 2 else any(TOP_P <= v <= 1 - TOP_P for v in p)
        if x['closed'] or not lively or SIDE.search(x['q']) or tags & {'hide-from-new', 'up-or-down'}:
            continue
        f = family(x)
        if per.get(x['event'], 0) >= 2 or fam.get(f, 0) >= SMALL_CAP.get(f, FAMILY_CAP):
            continue
        per[x['event']] = per.get(x['event'], 0) + 1
        fam[f] = fam.get(f, 0) + 1
        if x['cat'] != 'ru' and cats.get(x['cat'], 0) >= PER_CAT:
            spare.append(x)
            continue
        cats[x['cat']] = cats.get(x['cat'], 0) + 1
        out.append(x)
    ru = [x for x in out if x['cat'] == 'ru'][:RU_CAP]
    rest = [x for x in out + spare if x['cat'] != 'ru']
    return sorted(ru + rest[:TOP - len(ru)], key=lambda x: -x['vol'])


def events_rows(raw):
    rows = []
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict):
            continue
        for m in e.get('markets') or []:
            x = parse(m, e) if isinstance(m, dict) else None
            if x:
                rows.append(x)
    return rows


def refresh(connect, get=fetch, now=None, tr=None):
    """One feed cycle: the top list, then every market a group pinned or has open bets on, then settlement."""
    now = now or time.time()
    errors = []
    top = None
    rows = {}
    # Three pages of the most traded events, plus events tagged with Russia and Ukraine.
    for params in ([dict(offset=o, limit=100) for o in (0, 100, 200)] + [dict(tag_slug=s, limit=50) for s in ('russia', 'ukraine')]):
        try:
            raw = get('/events', active='true', closed='false', order='volume24hr', ascending='false', **params)
            rows.update((x['id'], x) for x in events_rows(raw))
        except Exception as e:
            errors.append('events ' + type(e).__name__)
    if not rows:
        try:
            raw = get('/markets', active='true', closed='false', order='volume24hr', ascending='false', limit=200)
            rows.update((x['id'], x) for x in map(parse, raw if isinstance(raw, list) else []) if x)
        except Exception as e:
            errors.append('top ' + type(e).__name__)
    top = pick_top(list(rows.values())) if rows else None
    with closing(connect()) as db, db:
        fresh = {x['id'] for x in top or []}
        if top:
            db.execute('UPDATE pm_poly SET top=NULL')
            for i, x in enumerate(top):
                store(db, x, now, i + 1)
        # Everything a group can still bet on or is waiting to be paid for, unless the top list just refreshed it.
        wanted = [i for i, in db.execute("""SELECT id FROM pm_poly WHERE status IN ('open','closed') AND (top IS NOT NULL OR
            id IN (SELECT id FROM pm_pin) OR id IN (SELECT m FROM pm_bet WHERE kind='poly' AND pay IS NULL)) ORDER BY seen LIMIT 60""") if i not in fresh][:40]
    for i in wanted:
        try:
            x = parse(get('/markets/' + i))
        except Exception as e:
            errors.append(i + ' ' + type(e).__name__)
            continue
        if x:
            with closing(connect()) as db, db:
                store(db, x, now)
    with closing(connect()) as db, db:
        settle(db, now)
    try:
        translate_new(connect, tr)
    except Exception as e:
        errors.append('translate ' + type(e).__name__)
    return errors


# ---------- translation ----------

def translate(texts):
    """English questions to Russian. DeepL when DEEPL_API_KEY is set, otherwise the free Google endpoint."""
    key = os.environ.get('DEEPL_API_KEY', '').strip()
    if key:
        host = 'api-free.deepl.com' if key.endswith(':fx') else 'api.deepl.com'
        body = json.dumps(dict(text=texts, source_lang='EN', target_lang='RU')).encode()
        req = Request(f'https://{host}/v2/translate', body, {'Authorization': 'DeepL-Auth-Key ' + key, 'Content-Type': 'application/json'})
        with urlopen(req, timeout=15) as r:
            return [x['text'] for x in json.load(r)['translations']]
    def google(s):
        url = 'https://translate.googleapis.com/translate_a/single?' + urlencode(dict(client='gtx', sl='en', tl='ru', dt='t', q=s))
        with urlopen(Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=10) as r:
            return ''.join(part[0] for part in json.load(r)[0] if part and part[0])
    # One request per batch keeps us well under Google's rate limit; per-item only if lines got merged.
    clean = [' '.join(s.split()) for s in texts]
    lines = google('\n'.join(clean)).split('\n')
    if len(lines) == len(clean):
        return lines
    out = []
    for s in clean:
        out.append(google(s))
        time.sleep(0.5)
    return out


_pause = [0]


def translate_new(connect, tr=None):
    tr = tr or translate
    if time.time() < _pause[0]:
        return
    with closing(connect()) as db:
        rows = db.execute("""SELECT id,q FROM pm_poly WHERE q_ru IS NULL AND status IN ('open','closed') AND (top IS NOT NULL OR id IN (SELECT id FROM pm_pin))
            ORDER BY coalesce(top,999) LIMIT ?""", (TRANSLATE_PER_CYCLE,)).fetchall()
    for i in range(0, len(rows), 20):
        part = rows[i:i + 20]
        try:
            done = tr([q for _, q in part])
        except Exception as e:
            # The translator refused (rate limit or network): show originals and retry in 30 minutes.
            _pause[0] = time.time() + 1800
            print('Polymarket translate', type(e).__name__, flush=True)
            return
        with closing(connect()) as db, db:
            for (mid, q), ru in zip(part, done):
                if ru and ru.strip():
                    db.execute('UPDATE pm_poly SET q_ru=? WHERE id=? AND q=?', (ru.strip()[:300], mid, q))


def one(market_id, get=fetch):
    """A fresh price for one market, used to confirm a bet."""
    try:
        return parse(get('/markets/' + market_id))
    except Exception:
        return None


def slug_of(link):
    """polymarket.com/event/<event>[/<market>] or a bare slug -> ('event'|'market', slug)."""
    link = link.strip()
    if '/' not in link:
        return 'market', link
    parts = [p for p in urlparse(link if '://' in link else 'https://' + link).path.split('/') if p]
    if len(parts) >= 3 and parts[0] == 'event':
        return 'market', parts[2]
    if len(parts) >= 2 and parts[0] in ('event', 'market'):
        return parts[0], parts[1]
    return None, None


def pin(connect, c, u, link, title='', get=fetch):
    """Admin: add Polymarket markets to this group. Returns a reply for the chat."""
    kind, slug = slug_of(link)
    if not slug or not re.fullmatch(r'[a-zA-Z0-9_.-]{2,200}', slug):
        return 'Пришли ссылку вида polymarket.com/event/...'
    try:
        if kind == 'market':
            raw = get('/markets', slug=slug)
        else:
            events = get('/events', slug=slug)
            raw = (events[0] or {}).get('markets', []) if isinstance(events, list) and events else []
    except Exception as e:
        return 'Polymarket не ответил (' + type(e).__name__ + '). Попробуй позже'
    rows = [x for x in map(parse, raw if isinstance(raw, list) else []) if x and not x['closed']][:8]
    if not rows:
        return 'Открытых рынков по этой ссылке не нашлось'
    now = time.time()
    with closing(connect()) as db, db:
        for x in rows:
            store(db, x, now)
            db.execute('INSERT OR REPLACE INTO pm_pin VALUES(?,?,?,?,?)', (c, x['id'], title[:120] if len(rows) == 1 else '', u, int(now)))
    return 'Добавлено в прогнозы группы:\n' + '\n'.join(f'№{x["id"]} · {x["q"]}' for x in rows)


def unpin(connect, c, market_id):
    with closing(connect()) as db, db:
        n = db.execute('DELETE FROM pm_pin WHERE c=? AND id=?', (c, market_id)).rowcount
    return 'Убрано из прогнозов группы' if n else 'Такого закреплённого рынка нет'


# ---------- odds and money ----------

def odds(p):
    return max(1.01, int((1 - MARGIN) / p * 100) / 100) if p > 0 else 0


def bettable(p):
    return MIN_P <= p <= MAX_P


def take(db, c, u, n, t, stake, label, nonce):
    bank.ensure(db, c, u, n)
    safe = bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u)
    check(stake <= safe, 'В кошельке недостаточно игровых ₽')
    bank.log(db, c, u, t, 'pm_stake', stake, -stake, label, nonce)
    import season
    season.bet(db, c, u, int(t), stake, 'markets')   # Новогодний сезон: ❄ and tree toys for the stake


def payout(db, bet_id, c, u, stake, pay, t, label):
    """Pay a settled bet into the safe. Profit counts as betting profit, like a football win."""
    db.execute('UPDATE pm_bet SET pay=?,done=? WHERE id=?', (pay, int(t), bet_id))
    if pay:
        bank.log(db, c, u, t, 'pm_pay', pay, pay, label)
        if pay > stake:
            db.execute('INSERT OR IGNORE INTO rights12(c,u) VALUES(?,?)', (c, u))
            db.execute('UPDATE rights12 SET gain=gain+? WHERE c=? AND u=?', (pay - stake, c, u))


def notify(db, c, text):
    if db.execute("SELECT 1 FROM club_quiet WHERE chat=? AND game='markets'", (c,)).fetchone():
        return
    db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'markets',key,? FROM rooms WHERE chat=?", (text[:3800], c))


def money(n):
    return f'{n:,}'.replace(',', ' ') + ' ₽'


def settle(db, now):
    # Polymarket bets: fixed odds, refunded when the market is voided.
    for status, result, mid, q, outcomes in db.execute(
            "SELECT status,result,id,coalesce(q_ru,q),outcomes FROM pm_poly WHERE status IN ('resolved','void') AND id IN (SELECT m FROM pm_bet WHERE kind='poly' AND pay IS NULL)").fetchall():
        names = json.loads(outcomes)
        wins = {}
        for bid, c, u, n, side, stake, k in db.execute(
                "SELECT id,c,u,n,side,stake,odds FROM pm_bet WHERE kind='poly' AND m=? AND pay IS NULL", (mid,)).fetchall():
            pay = stake if status == 'void' else int(stake * k) if side == result else 0
            payout(db, bid, c, u, stake, pay, now, 'Прогноз · ' + q[:40])
            if pay > stake:
                wins.setdefault(c, []).append(f'{n} · +{money(pay - stake)}')
        for c, lines in wins.items():
            notify(db, c, f'P28  /  Прогнозы\n«{q[:200]}» · исход: {YES.get(names[result], names[result])}\n' + '\n'.join(lines))
    # Polymarket bets on a market that stayed closed and unresolved for 30 days are refunded.
    for mid, in db.execute("SELECT id FROM pm_poly WHERE status='closed' AND ends>0 AND ends<?", (now - 30 * 86400,)).fetchall():
        db.execute("UPDATE pm_poly SET status='void' WHERE id=?", (mid,))
    # Group markets decided by vote: call for votes when betting closes, settle when the window ends.
    for mid, c, q, options in db.execute("SELECT id,c,q,options FROM pm_own WHERE status='open' AND vote=1 AND asked=0 AND ends<=?", (now,)).fetchall():
        db.execute('UPDATE pm_own SET asked=1 WHERE id=?', (mid,))
        notify(db, c, f'P28  /  Прогнозы\nПриём ставок закрыт: «{q[:200]}»\nАвтор тоже ставил, поэтому итог решает группа. Голосуйте в «Прогнозах» → «Группа»: {QUORUM} голоса за вариант решают сразу, иначе через {VOTE_HOURS} ч побеждает лидер')
    for mid, c, q in db.execute("SELECT id,c,q FROM pm_own WHERE status='open' AND vote=1 AND ends<?", (now - VOTE_HOURS * 3600,)).fetchall():
        tally = votes(db, mid)
        top = max(tally.values(), default=0)
        leaders = [k for k, v in tally.items() if v == top]
        if top >= 2 and len(leaders) == 1:
            notify(db, c, 'P28  /  Прогнозы · голосование\n' + resolve_own(db, mid, leaders[0], now))
        else:
            void_own(db, mid, now)
            notify(db, c, f'P28  /  Прогнозы\nПо рынку «{q[:200]}» группа не договорилась. Ставки вернулись')
    # Group markets the author forgot: refunded a week after closing.
    for mid, c, q in db.execute("SELECT id,c,q FROM pm_own WHERE status='open' AND vote=0 AND ends<?", (now - 7 * 86400,)).fetchall():
        void_own(db, mid, now)
        notify(db, c, f'P28  /  Прогнозы\nРынок «{q[:200]}» не получил итога за неделю. Ставки вернулись')


def votes(db, mid):
    tally = {}
    for side, in db.execute('SELECT side FROM pm_vote WHERE m=?', (mid,)):
        tally[side] = tally.get(side, 0) + 1
    return tally


def own_pool(db, mid, count):
    pool = [0] * count
    for side, s in db.execute("SELECT side,sum(stake) FROM pm_bet WHERE kind='own' AND m=? GROUP BY side", (str(mid),)):
        pool[side] += s
    return pool


def void_own(db, mid, now):
    db.execute("UPDATE pm_own SET status='void',done=? WHERE id=?", (int(now), mid))
    for bid, c, u, s in db.execute("SELECT id,c,u,stake FROM pm_bet WHERE kind='own' AND m=? AND pay IS NULL", (str(mid),)).fetchall():
        payout(db, bid, c, u, s, s, now, 'Возврат · рынок №' + str(mid))


def resolve_own(db, mid, result, now):
    q, options = db.execute('SELECT q,options FROM pm_own WHERE id=?', (mid,)).fetchone()
    options = json.loads(options)
    pool = own_pool(db, mid, len(options))
    total, win = sum(pool), pool[result]
    if not win:
        void_own(db, mid, now)
        db.execute("UPDATE pm_own SET status='resolved',result=? WHERE id=?", (result, mid))
        return f'Итог «{q}» · {options[result]}. На этот исход никто не ставил, ставки вернулись'
    db.execute("UPDATE pm_own SET status='resolved',result=?,done=? WHERE id=?", (result, int(now), mid))
    lines = []
    for bid, c, u, n, side, s in db.execute("SELECT id,c,u,n,side,stake FROM pm_bet WHERE kind='own' AND m=? AND pay IS NULL", (str(mid),)).fetchall():
        pay = s * total // win if side == result else 0
        payout(db, bid, c, u, s, pay, now, 'Прогноз группы №' + str(mid))
        if pay > s:
            lines.append(f'{n} · +{money(pay - s)}')
    return f'Итог «{q}» · {options[result]}\nБанк {money(total)}' + ('\n' + '\n'.join(lines) if lines else '')


# ---------- API ----------

def chat_of(db, key):
    row = db.execute('SELECT chat FROM rooms WHERE key=?', (key,)).fetchone()
    check(row, 'Открой /markets в группе')
    return row[0]


def poly_row(r, title=None):
    mid, q, outcomes, prices, ends, vol, image, status, result, top, seen, closed, history, cat, q_ru, move = r
    prices = json.loads(prices)
    fresh = time.time() - seen < STALE
    return dict(id=mid, q=q, title=title or '', outcomes=[YES.get(x, x) for x in json.loads(outcomes)], prices=prices,
                odds=[odds(p) if status == 'open' and not closed and fresh and bettable(p) else 0 for p in prices],
                ends=ends, vol=round(vol), image=image, status=status, result=result, top=top, history=json.loads(history)[-40:],
                cat=cat or 'fun', ru=q_ru or '', move=round(move or 0, 3))


POLY = 'id,q,outcomes,prices,ends,vol,image,status,result,top,seen,closed,history,cat,q_ru,move'


def view(db, c, u, n):
    bank.ensure(db, c, u, n)
    if bank.economy.started(db,c):bank.daily(db,c,u,int(time.time()))
    top = [poly_row(r) for r in db.execute(f'SELECT {POLY} FROM pm_poly WHERE top IS NOT NULL ORDER BY top')]
    pinned = [poly_row(r[:-1], r[-1]) for r in db.execute(
        f"SELECT {','.join('p.' + x for x in POLY.split(','))},g.title FROM pm_pin g JOIN pm_poly p ON p.id=g.id WHERE g.c=? AND p.status IN ('open','closed') ORDER BY g.t DESC", (c,))]
    own = []
    for mid, author, aname, q, options, ends, status, result, t, vote in db.execute(
            "SELECT id,author,aname,q,options,ends,status,result,t,vote FROM pm_own WHERE c=? AND (status='open' OR done>?) ORDER BY status<>'open',ends", (c, time.time() - 3 * 86400)).fetchall():
        options = json.loads(options)
        bets = db.execute("SELECT n,side,sum(stake) FROM pm_bet WHERE kind='own' AND m=? GROUP BY u,side ORDER BY sum(stake) DESC", (str(mid),)).fetchall()
        ballots = db.execute('SELECT u,n,side FROM pm_vote WHERE m=?', (mid,)).fetchall()
        own.append(dict(id=mid, author=author, aname=aname, q=q, options=options, ends=ends, status=status, result=result, t=t,
                        vote=bool(vote), until=ends + VOTE_HOURS * 3600, quorum=QUORUM,
                        votes=[sum(1 for x in ballots if x[2] == i) for i in range(len(options))],
                        voters=[dict(n=x[1], side=x[2]) for x in ballots], myvote=next((x[2] for x in ballots if x[0] == u), None),
                        pool=own_pool(db, mid, len(options)), bets=[dict(n=a, side=b, stake=s) for a, b, s in bets]))
    mine = []
    for bid, kind, m, side, stake, k, t, pay in db.execute(
            'SELECT id,kind,m,side,stake,odds,t,pay FROM pm_bet WHERE c=? AND u=? ORDER BY id DESC LIMIT 60', (c, u)).fetchall():
        if kind == 'poly':
            row = db.execute('SELECT coalesce((SELECT title FROM pm_pin WHERE c=? AND id=pm_poly.id),q_ru,q),outcomes,status,result FROM pm_poly WHERE id=?', (c, m)).fetchone() or ('Рынок', '[]', '', None)
            names = json.loads(row[1])
            label = YES.get(names[side], names[side]) if side < len(names) else '?'
        else:
            row = db.execute('SELECT q,options,status,result FROM pm_own WHERE id=?', (int(m),)).fetchone() or ('Рынок', '[]', '', None)
            names = json.loads(row[1])
            label = names[side] if side < len(names) else '?'
        state = 'open' if pay is None else 'won' if row[2] == 'resolved' and row[3] == side and pay else 'lost' if not pay else 'refund'
        mine.append(dict(id=bid, kind=kind, m=m, q=row[0], side=label, stake=stake, odds=k, t=t, pay=pay, state=state))
    safe = bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u)
    held = bank.first(db, 'SELECT coalesce(sum(stake),0) FROM pm_bet WHERE c=? AND u=? AND pay IS NULL', c, u)
    return dict(cats=CATS, me=u, admin=u in admins(), safe=safe, held=held, top=top, pinned=pinned, own=own, mine=mine,
                hours=HOURS, min=MIN_STAKE, t=int(time.time()))


def bet_poly(connect, c, u, n, b, fresh):
    mid = b.get('m')
    side, stake, nonce = b.get('side'), b.get('stake'), b.get('nonce')
    check(isinstance(mid, str) and type(side) == int and type(stake) == int and isinstance(nonce, str) and re.fullmatch('[a-zA-Z0-9-]{12,64}', nonce), 'Проверь ставку')
    check(MIN_STAKE <= stake <= MAX_STAKE, f'Ставка от {MIN_STAKE} до {money(MAX_STAKE)}')
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM pm_bet WHERE c=? AND u=? AND nonce=?', (c, u, nonce)).fetchone():
            return 'same'
        row = db.execute('SELECT status,q FROM pm_poly WHERE id=?', (mid,)).fetchone()
        check(row, 'Рынок недоступен')
        check(db.execute('SELECT 1 FROM pm_pin WHERE c=? AND id=?', (c, mid)).fetchone()
              or db.execute('SELECT top FROM pm_poly WHERE id=?', (mid,)).fetchone()[0], 'Рынок недоступен')
        check(fresh, 'Polymarket не ответил. Попробуй через минуту')
        store(db, fresh, time.time())
        check(not fresh['closed'] and not fresh['resolved'] and 0 <= side < len(fresh['prices']), 'Приём ставок на этот рынок закрыт')
        p = fresh['prices'][side]
        check(bettable(p), 'Исход почти решён, ставки не принимаются')
        k = odds(p)
        if k < float(b.get('odds') or 0):
            raise Reject('Коэффициент изменился. Проверь и подтверди ещё раз', odds=k, side=side)
        t = int(time.time())
        bank.collect_user(db, c, u, t)   # Overdue debts are taken from the wallet before any new spending.
        take(db, c, u, n, t, stake, 'Прогноз · ' + row[1][:40], nonce)
        db.execute("INSERT INTO pm_bet(c,u,n,kind,m,side,stake,odds,t,nonce) VALUES(?,?,?,'poly',?,?,?,?,?,?)", (c, u, n, mid, side, stake, k, t, nonce))
    return k


def act(connect, c, u, n, b):
    """Group-market actions and bets. Runs in one write transaction."""
    op = b.get('op')
    now = time.time()
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        bank.ensure(db, c, u, n)
        bank.collect_user(db, c, u, int(now))   # Overdue debts are taken from the wallet before any new spending.
        if op == 'create':
            q = ' '.join(str(b.get('q') or '').split())
            options = [' '.join(str(x).split())[:30] for x in (b.get('options') or ['Да', 'Нет'])]
            hours = b.get('hours')
            check(5 <= len(q) <= 140, 'Вопрос от 5 до 140 символов')
            check(2 <= len(options) <= 4 and all(options) and len(set(o.lower() for o in options)) == len(options), 'От 2 до 4 разных вариантов')
            check(hours in HOURS, 'Выбери срок')
            check(db.execute("SELECT count(*) FROM pm_own WHERE c=? AND author=? AND status='open'", (c, u)).fetchone()[0] < 3, 'У тебя уже 3 открытых рынка')
            mid = db.execute('INSERT INTO pm_own(c,author,aname,q,options,ends,t) VALUES(?,?,?,?,?,?,?)',
                             (c, u, n, q, json.dumps(options, ensure_ascii=False), int(now + hours * 3600), int(now))).lastrowid
            notify(db, c, f'P28  /  Прогнозы\n{n} открывает рынок №{mid}\n«{q}»\nВарианты: ' + ' · '.join(options) + f'\nПриём ставок {hours} ч')
            return dict(ok=mid)
        mid = b.get('id')
        check(type(mid) == int, 'Выбери рынок')
        row = db.execute('SELECT author,q,options,ends,status,vote FROM pm_own WHERE id=? AND c=?', (mid, c)).fetchone()
        check(row, 'Рынок не найден')
        author, q, options, ends, status, vote = row
        options = json.loads(options)
        admin = u in admins()
        boss = u == author or admin
        if op == 'bet':
            side, stake, nonce = b.get('side'), b.get('stake'), b.get('nonce')
            check(type(side) == int and 0 <= side < len(options) and type(stake) == int and isinstance(nonce, str) and re.fullmatch('[a-zA-Z0-9-]{12,64}', nonce), 'Проверь ставку')
            if db.execute('SELECT 1 FROM pm_bet WHERE c=? AND u=? AND nonce=?', (c, u, nonce)).fetchone():
                return dict(ok=True)
            check(status == 'open' and now < ends, 'Приём ставок закрыт')
            check(MIN_STAKE <= stake <= MAX_STAKE, f'Ставка от {MIN_STAKE} до {money(MAX_STAKE)}')
            other = db.execute("SELECT side FROM pm_bet WHERE kind='own' AND m=? AND u=? LIMIT 1", (str(mid), u)).fetchone()
            check(not other or other[0] == side, 'Ты уже ставишь на другой вариант этого рынка')
            take(db, c, u, n, int(now), stake, 'Прогноз группы №' + str(mid), nonce)
            db.execute("INSERT INTO pm_bet(c,u,n,kind,m,side,stake,t,nonce) VALUES(?,?,?,'own',?,?,?,?,?)", (c, u, n, str(mid), side, stake, int(now), nonce))
            if u == author and not vote:
                # The author has a stake now, so the outcome moves to a group vote.
                db.execute('UPDATE pm_own SET vote=1 WHERE id=?', (mid,))
                notify(db, c, f'P28  /  Прогнозы\n{n} ставит на свой рынок «{q[:200]}». Итог решит голосование группы')
            return dict(ok=True)
        if op == 'vote':
            result = b.get('result')
            check(vote and status == 'open', 'Итог этого рынка объявляет автор')
            check(now >= ends, 'Голосование начнётся после закрытия приёма ставок')
            check(type(result) == int and 0 <= result < len(options), 'Выбери исход')
            db.execute('INSERT OR REPLACE INTO pm_vote VALUES(?,?,?,?,?)', (mid, u, n, result, int(now)))
            if votes(db, mid).get(result, 0) >= QUORUM:
                notify(db, c, 'P28  /  Прогнозы · голосование\n' + resolve_own(db, mid, result, now))
            return dict(ok=True)
        check(boss, 'Это может только автор рынка')
        check(status == 'open', 'Рынок уже закрыт')
        if op == 'close':
            db.execute('UPDATE pm_own SET ends=? WHERE id=?', (int(min(ends, now)), mid))
            return dict(ok=True)
        if op == 'void':
            check(admin or not vote or now < ends, 'Когда идёт голосование, отменить рынок может только админ')
            void_own(db, mid, now)
            notify(db, c, f'P28  /  Прогнозы\nРынок «{q}» отменён. Ставки вернулись')
            return dict(ok=True)
        if op == 'resolve':
            result = b.get('result')
            check(type(result) == int and 0 <= result < len(options), 'Выбери исход')
            check(admin or not vote, 'Автор тоже ставил, поэтому итог решает голосование группы')
            check(now >= ends, 'Итог можно объявить после окончания приёма ставок. Закрой приём раньше, если событие уже случилось')
            notify(db, c, 'P28  /  Прогнозы\n' + resolve_own(db, mid, result, now))
            return dict(ok=True)
    raise Reject('Неизвестное действие')


def install(app, connect, auth):
    import asyncio
    from aiohttp import web

    async def api(request):
        try:
            b = await request.json()
            check(isinstance(b, dict) and isinstance(b.get('auth'), str), 'Открой /markets в группе')
            key, u, n, _ = await asyncio.to_thread(auth, b['auth'])
            with closing(connect()) as db:
                c = chat_of(db, key)
            op = b.get('op', 'view')
            if op == 'bet' and b.get('kind') == 'poly':
                fresh = await asyncio.to_thread(one, str(b.get('m')))
                got = await asyncio.to_thread(bet_poly, connect, c, u, n, b, fresh)
                out = {'placed': got}
            elif op in ('create', 'bet', 'close', 'void', 'resolve', 'vote'):
                out = await asyncio.to_thread(act, connect, c, u, n, b)
            else:
                check(op == 'view', 'Неизвестный запрос')
                out = {}
            with closing(connect()) as db:
                out.update(view(db, c, u, n))
            return web.json_response(out, headers={'Cache-Control': 'no-store'})
        except Reject as e:
            return web.json_response({'error': str(e), **e.extra}, status=409)
        except Exception as e:
            print('Markets', type(e).__name__, e, flush=True)
            return web.json_response({'error': 'Открой раздел заново через /markets в группе'}, status=400)

    app.router.add_post('/markets-api', api)


def worker(connect):
    """Background loop: keeps prices fresh and pays out resolved markets."""
    while True:
        try:
            errors = refresh(connect)
            if errors:
                print('Polymarket', ', '.join(errors[:5]), flush=True)
        except Exception as e:
            print('Polymarket loop', type(e).__name__, e, flush=True)
        time.sleep(CYCLE)


def command(db, c):
    """Short text for /markets in the chat."""
    top = db.execute('SELECT coalesce(q_ru,q),prices,outcomes FROM pm_poly WHERE top IS NOT NULL ORDER BY top LIMIT 5').fetchall()
    own = db.execute("SELECT id,q FROM pm_own WHERE c=? AND status='open' ORDER BY ends LIMIT 5", (c,)).fetchall()
    lines = ['🔮 P28 Прогнозы · игровые ₽']
    if top:
        lines.append('Топ Polymarket')
        for q, prices, outcomes in top:
            p, names = json.loads(prices), json.loads(outcomes)
            lines.append(f'· {q[:80]} — {YES.get(names[0], names[0])} {round(p[0] * 100)}%')
    else:
        lines.append('Рынки Polymarket загружаются')
    if own:
        lines.append('Рынки группы')
        lines.extend(f'· №{i} {q[:80]}' for i, q in own)
    return '\n'.join(lines)
