"""Product analytics: anonymous usage events for PostHog.

Rules this module keeps:
* The game never waits for it. A request only drops a note into a bounded queue; one background thread does the
  rest. When PostHog is slow or down, notes are kept for a while and then thrown away.
* Nothing personal leaves the server. A player is a hash with a random salt that lives only in the bot's database.
  Names, @nicks, Telegram ids, photos, messages, chat titles and error texts are never sent: every property below
  is a number, a yes/no or a word from the lists in this file.
* It is off until start() is called, and only `python server.py` calls it, so tests never send anything.
"""
from collections import OrderedDict, deque
from contextlib import closing
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import parse_qsl
from urllib.request import Request, urlopen
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import threading
import time
import uuid

from aiohttp import web

# The project key is public by design: it can only add events, not read or change anything in PostHog.
KEY = 'phc_z7ohN25Rqwy5YcDU9TmLnogCx5fAyWrKNnmEKHbXDfda'
HOST = 'https://us.i.posthog.com'

VISIT_GAP = 30 * 60      # a new visit starts after this long without requests
QUEUE_MAX = 1000         # requests waiting for the worker; the rest are dropped
OUT_MAX = 2000           # events waiting for PostHog; the oldest are dropped
BATCH = 100
FLUSH_EVERY = 5
SCAN_EVERY = 15
TIMEOUT = 5

GAMES = {'durak', 'poker', '21', 'nard', 'city', 'mafia', 'bag'}
PAID = {'durak', 'poker', '21', 'bag'}      # tables with a wallet buy-in
CASINO = {'flight', 'mine', 'slots', 'plinko', 'dice'}
PATHS = {'/api': 'uno', '/table': 'home', '/bank-api': 'bank', '/sport-api': 'sport', '/stocks-api': 'stocks',
         '/markets-api': 'markets', '/business-api': 'business'}
ENTRIES = GAMES | {'home', 'uno', 'film', 'duel', 'season', 'casino', 'bank', 'exchange', 'transactions', 'missions', 'shop',
                   'card', 'rich', 'profile', 'settings', 'achievements', 'sport', 'sportlive', 'markets', 'stocks',
                   'business', 'admin'}
TABLE = {'join': 'table_joined', 'start': 'match_started', 'rematch': 'rematch_requested'}
SEASON = {'open', 'reroll', 'claim', 'buy', 'boost', 'collection', 'bazaar'}
DUEL = {'challenge', 'accept', 'decline', 'cancel'}
MONEY = {   # economy_action: section → the actions worth counting
    'bank': {'save', 'redeem', 'borrow', 'repay', 'offer', 'cancel', 'decline', 'accept', 'peerpay'},
    'stocks': {'deposit', 'withdraw', 'fx', 'cancel'},
    'markets': {'create', 'vote', 'close', 'void', 'resolve'},
    'business': {'buy', 'sell', 'upgrade', 'service', 'supply', 'joint', 'jointIn', 'jointOut', 'jointSponsor', 'jointClose',
                 'jointAdd', 'jointRemove', 'resolve', 'govBid', 'govCancel', 'govSub', 'group', 'deposit', 'withdraw',
                 'sponsor', 'bid', 'vote', 'branch', 'configure', 'train', 'broadcast', 'team', 'merge', 'recover',
                 'bankrupt', 'publish', 'pool', 'pledge', 'unpledge', 'collect', 'manager', 'offer', 'accept', 'decline',
                 'borrow', 'repay'},
}


def whole(x):
    return x if type(x) is int and 0 <= x <= 10 ** 12 else None


def word(x, allowed):
    return x if isinstance(x, str) and x in allowed else None


def describe(path, a):
    """What a request means: (section or None, event or None, properties). Reads only fields it knows."""
    op = a.get('op', 'view')
    section = PATHS[path]
    if path == '/api':
        return section, TABLE.get(op) if isinstance(op, str) else None, {'game': 'uno'}
    if path == '/table':
        k = a.get('k')
        if k == 'home':
            act = a.get('act', 'view')
            if op == 'season':
                return 'season', 'season_action' if word(act, SEASON) else None, {'action': word(act, SEASON)}
            if op == 'duel':
                return None, 'duel_action' if word(act, DUEL) else None, {'action': word(act, DUEL)}
            return 'home', None, {}
        k = word(k, GAMES)
        return k, TABLE.get(op) if k and isinstance(op, str) else None, {'game': k}
    if path == '/bank-api' and op == 'arcade':
        game = word(a.get('action'), CASINO)
        return 'casino', 'casino_played' if game else None, {'game': game, 'stake': whole(a.get('arg'))}
    if path == '/bank-api' and op == 'shop':
        return section, 'shop_purchase', {}
    if path == '/sport-api':
        if 'picks' in a:
            picks = a['picks']
            return section, 'sport_bet_placed', {'picks': len(picks) if isinstance(picks, list) else None, 'stake': whole(a.get('stake'))}
        if 'cashout' in a:
            return section, 'sport_cashout', {}
        # The pinned-match chip asks for scores from the club and Uno pages: nobody opened the section.
        return None if a.get('view') == 'ticker' or 'match' in a else section, None, {}
    if path == '/markets-api' and op == 'bet':
        return section, 'market_bet_placed', {'market': word(a.get('kind'), {'poly', 'own'}), 'stake': whole(a.get('stake'))}
    if path == '/stocks-api' and op == 'order':
        return section, 'stock_order_placed', {'side': word(a.get('side'), {'buy', 'sell'})}
    action = word(op, MONEY.get(section, ()))
    return section, 'economy_action' if action else None, {'section': section, 'action': action}


def entry(auth):
    """Which button brought the player: the known ending of the Mini App link."""
    start = dict(parse_qsl(auth)).get('start_param', '')
    if re.search(r'_film_[0-9]+$', start):
        return 'film'
    m = re.search(r'_p28_([a-z0-9]+?)(?:_[0-9]+)?$', start)
    return word(m.group(1), ENTRIES) or 'other' if m else 'uno'


def post_batch(host, key, events):
    body = json.dumps({'api_key': key, 'batch': events}, separators=(',', ':')).encode()
    with urlopen(Request(host + '/batch/', body, {'Content-Type': 'application/json'}), timeout=TIMEOUT) as r:
        r.read(1000)


def salt(connect):
    """A random secret made once and kept in the bot's own database, so ids are stable but cannot be reversed."""
    with closing(connect()) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS telemetry(k TEXT PRIMARY KEY,v TEXT NOT NULL)')
        db.execute("INSERT OR IGNORE INTO telemetry VALUES('salt',?)", (secrets.token_hex(32),))
        return db.execute("SELECT v FROM telemetry WHERE k='salt'").fetchone()[0].encode()


class Telemetry:
    def __init__(self, connect, signed, send):
        self.connect, self.signed, self.send = connect, signed, send
        self.salt = salt(connect)
        self.inbox = queue.Queue(QUEUE_MAX)
        self.out = deque(maxlen=OUT_MAX)
        self.visits, self.done, self.chats = {}, OrderedDict(), {}
        self.flushed = self.scanned = self.retry_at = 0.0
        self.failures = 0
        self.archive, self.album, self.duels = self.cursors()

    # ---- the only call made from the game's side

    def note(self, path, raw, status=200, at=None):
        """Never blocks and never raises. raw is the request body (bytes) or the already parsed arguments."""
        try:
            self.inbox.put_nowait((at or time.time(), path, raw, status))
        except Exception:
            pass   # the queue is full: losing a statistic is fine, slowing a move is not

    # ---- everything below runs in the background thread

    def alias(self, kind, x):
        return kind + '_' + hmac.new(self.salt, f'{kind}:{x}'.encode(), hashlib.sha256).hexdigest()[:24]

    def emit(self, event, chat, u, at, **props):
        props = {k: v for k, v in props.items() if v is not None}
        props.update(club=self.alias('club', chat), **{'$geoip_disable': True, '$lib': 'p28-server'})
        self.out.append(dict(event=event, distinct_id=self.alias('player', u), uuid=str(uuid.uuid4()), properties=props,
                             timestamp=datetime.fromtimestamp(at, timezone.utc).isoformat()))

    def handle(self, item):
        at, path, raw, status = item
        a = raw if isinstance(raw, dict) else json.loads(raw)
        if path not in PATHS or not isinstance(a, dict):
            return
        section, event, props = describe(path, a)
        ok = status < 400
        if not ok and not event:
            return
        key, u = self.signed(a.get('auth'))[:2]
        chat = self.chat(key)
        if chat is None:
            return
        visit = self.visits.get((chat, u))
        if not ok:
            # Counted only for players the club has let in. The reason stays here: it may contain a name.
            if visit:
                self.emit('action_refused', chat, u, at, section=section or 'duel', action=props.get('action') or event)
            return
        if not visit or at - visit['at'] > VISIT_GAP:
            visit = self.visits[chat, u] = dict(at=at, seen=set())
            self.emit('app_opened', chat, u, at, entry=entry(a['auth']), newcomer=self.newcomer(chat, u, at))
        visit['at'] = max(at, visit['at'])
        if section and section not in visit['seen']:
            visit['seen'].add(section)
            self.emit('section_opened', chat, u, at, section=section)
        if event and not self.repeated(u, a.get('nonce') or a.get('requestId')):
            self.emit(event, chat, u, at, **props)

    def repeated(self, u, nonce):
        """The app resends a request with the same nonce after a lost answer."""
        if not isinstance(nonce, str):
            return False
        if (u, nonce) in self.done:
            return True
        self.done[u, nonce] = 1
        if len(self.done) > 2000:
            self.done.popitem(last=False)
        return False

    def chat(self, key):
        if key not in self.chats:
            with closing(self.connect()) as db:
                row = db.execute('SELECT chat FROM rooms WHERE key=?', (key,)).fetchone()
            if not row:
                return None
            self.chats[key] = row[0]
        return self.chats[key]

    def newcomer(self, chat, u, at):
        """True on the first day in the club, so players from before the launch do not look new."""
        with closing(self.connect()) as db:
            row = db.execute('SELECT t FROM members37 WHERE c=? AND u=?', (chat, u)).fetchone()
        return bool(row and at - row[0] < 86400)

    def cursors(self):
        """Matches finished before the launch are not sent."""
        with closing(self.connect()) as db:
            one = lambda q: db.execute(q).fetchone()[0]
            return (one('SELECT coalesce(max(rowid),0) FROM club_archive'), one('SELECT coalesce(max(rowid),0) FROM album'),
                    {i for i, in db.execute("SELECT id FROM season_duel WHERE status='done'")})

    def scan(self, now):
        """Finished matches are read from the archive the club already keeps; the game code is not involved."""
        with closing(self.connect()) as db:
            tables = db.execute('SELECT rowid,chat,game,rev,body FROM club_archive WHERE rowid>? ORDER BY rowid LIMIT 200', (self.archive,)).fetchall()
            uno = db.execute("SELECT rowid,chat,'uno',rev,body FROM album WHERE rowid>? ORDER BY rowid LIMIT 200", (self.album,)).fetchall()
            duels = db.execute("SELECT id,c,a,b,winner,stake,tour,done FROM season_duel WHERE status='done'").fetchall()
            # A free match of the Турнир дня is archived like any other, but the wallet statistics do not have it.
            regular = {(chat, game, rev) for _, chat, game, rev, _ in tables + uno
                       if db.execute('SELECT 1 FROM b11_games WHERE c=? AND g=? AND rev=? LIMIT 1', (chat, game, rev)).fetchone()}
        for i, chat, game, rev, body in tables:
            self.archive = i
            b = json.loads(body)
            self.finished(chat, game, b['ps'], b.get('winners') or [], b.get('time') or now, (chat, game, rev) not in regular,
                          whole(b.get('stake')) if game in PAID else None)
        for i, chat, game, rev, body in uno:
            self.album = i
            b = json.loads(body)
            self.finished(chat, game, list(b['names']), b.get('winners') or b.get('places', [])[:1], now, (chat, game, rev) not in regular)
        for i, chat, a, b, winner, stake, tour, done in duels:
            if i not in self.duels:
                self.duels.add(i)
                self.finished(chat, 'duel', [a, b], [winner], done or now, bool(tour), whole(stake))

    def finished(self, chat, game, players, winners, at, tournament, stake=None):
        for u in players:
            self.emit('match_finished', chat, u, at, game=game, players=len(players), won=u in winners, tournament=tournament,
                      stake=None if tournament else stake)

    def flush(self, now):
        if not self.out or now < self.retry_at or (len(self.out) < BATCH and now - self.flushed < FLUSH_EVERY):
            return
        self.flushed = now
        batch = [self.out.popleft() for _ in range(min(BATCH, len(self.out)))]
        try:
            self.send(batch)
        except Exception as e:
            code = e.code if isinstance(e, HTTPError) else None
            self.failures += 1
            self.retry_at = now + min(300, 5 * 2 ** min(self.failures, 6))
            if code is None or code in (408, 429) or code >= 500:
                self.out.extendleft(reversed(batch[:OUT_MAX - len(self.out)]))
            if self.failures == 1:
                print('PostHog: события не ушли, повторю позже ·', code or type(e).__name__, flush=True)
        else:
            if self.failures:
                print('PostHog: связь восстановлена', flush=True)
            self.failures, self.retry_at = 0, 0.0

    def step(self, wait=1.0):
        """One turn of the worker. A broken request or row is skipped, the rest goes on."""
        try:
            item = self.inbox.get(timeout=wait) if wait else self.inbox.get_nowait()
        except queue.Empty:
            item = None
        now = time.time()
        if item:
            self.attempt(self.handle, item)
        if now - self.scanned >= SCAN_EVERY:
            self.scanned = now
            self.attempt(self.scan, now)
        self.attempt(self.flush, now)
        return item is not None

    @staticmethod
    def attempt(job, arg):
        try:
            job(arg)
        except ValueError:
            pass   # a foreign or outdated signature is ordinary noise
        except Exception as e:
            print('PostHog: пропускаю событие ·', type(e).__name__, flush=True)

    def run(self):
        while True:
            self.step()


client = None


def note(path, raw, status=200, at=None):
    if client:
        client.note(path, raw, status, at)


@web.middleware
async def middleware(request, handler):
    if not client or request.method != 'POST' or request.path not in PATHS:
        return await handler(request)
    at = time.time()
    response = await handler(request)
    try:
        # The handler has read the body, so aiohttp returns the copy it kept: no waiting here.
        note(request.path, await request.read(), response.status, at)
    except Exception:
        pass
    return response


def start(connect, signed):
    """Called once by `python server.py`. A failure here never stops the bot."""
    global client
    key = os.getenv('POSTHOG_KEY', KEY).strip()
    host = os.getenv('POSTHOG_HOST', HOST).strip().rstrip('/')
    if not key.startswith('phc_') or not host.startswith('https://'):
        print('PostHog: аналитика выключена', flush=True)
        return
    try:
        t = Telemetry(connect, signed, lambda events: post_batch(host, key, events))
        threading.Thread(target=t.run, daemon=True).start()
        client = t
        print('PostHog: аналитика включена', flush=True)
    except Exception as e:
        print('PostHog: аналитика не запустилась ·', type(e).__name__, flush=True)
