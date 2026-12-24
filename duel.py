"""Снежная дуэль (Новогодний сезон, волна 2): one on one, half a minute.

- A challenge names a player or is open (the first who accepts plays). The challenger's stake (500–25 000 ₽) leaves
  the wallet at once and waits in escrow (season_duel, counted in the club capital as money on a table); it comes
  back when the challenge is declined, cancelled or nobody accepts it within 10 minutes. At most two open challenges
  per player, 60 seconds between two challenges of the same player to the same target. The one who accepts pays
  the same stake. 2% of the pot goes to the club fund (bank.rake, like every money table).
- After the accept both players open the duel ('ready'); the first round starts 3 seconds after both are in, or at
  the latest 60 seconds after the accept. Three rounds of 8 seconds: each player secretly picks the lane to throw at
  and the lane to dodge into (left, centre, right). A throw hits when the other player dodged into that lane; both
  can hit in one round. One «ледышка» per duel: its hit counts double. A player who did not pick in time gets random
  lanes (and no ледышка). More hits after three rounds wins; a tie plays up to two rounds of sudden death, then the
  pot is split. Picks stay hidden until both are in or the round runs out; the server resolves rounds on every
  request and from the scheduler, so a closed app never stalls a duel.
- Season: ❄, pass experience, tree toys and tasks only for a stake from 1 000 ₽ and at most 4 duels a day for the
  same pair (season.match with its pair cap). The winner of a counted duel finds a toy with 15%.
- Турнир дня, «Дуэльный круг»: 20:00–23:00 a duel can be played for free on tournament snowballs (stake 0, no
  wallet). tourney.record_duel counts only the first duel of a pair per evening.
- From the group: «/дуэль 5000» as a reply, with @nick, or without anyone (open). The bot posts the challenge with
  the buttons «Принять» (a deep link into the Mini App: startapp=<room>_p28_duel_<id>) and «Отказаться» (callback
  duel:no:<id>). The result goes to the group as one line.
"""
import json
import re
import time

import bank
import season
from bank import first, need
from game import rng

MIN, MAX = 500, 25_000
SEASON_MIN = 1000
ROUND, ROUNDS, SUDDEN = 8, 3, 2
READY, COUNTDOWN, REVEAL = 60, 3, 3
EXPIRE = 600
OPEN_MAX, COOLDOWN = 2, 60
LANES = ('left', 'center', 'right')
LANE_NAMES = ('слева', 'центр', 'справа')
LIVE = ('ready', 'live')
DONE = ('done', 'declined', 'expired', 'cancelled')


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS season_duel(id INTEGER PRIMARY KEY,c INTEGER,a TEXT,b TEXT,stake INTEGER NOT NULL DEFAULT 0,
        tour INTEGER NOT NULL DEFAULT 0,status TEXT NOT NULL DEFAULT 'open',src TEXT,t INTEGER,acc INTEGER,body TEXT,
        winner TEXT,msg INTEGER,done INTEGER,rake INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS season_duel_c ON season_duel(c,status);
    CREATE TABLE IF NOT EXISTS season_handle(c INTEGER,nick TEXT,u TEXT,t INTEGER,PRIMARY KEY(c,nick));
    """)


COLS = ('id', 'c', 'a', 'b', 'stake', 'tour', 'status', 'src', 't', 'acc', 'body', 'winner', 'msg', 'done', 'rake')


def row(db, did):
    r = db.execute('SELECT ' + ','.join(COLS) + ' FROM season_duel WHERE id=?', (did,)).fetchone()
    if not r:
        return None
    d = dict(zip(COLS, r))
    d['body'] = json.loads(d['body'] or '{}')
    return d


def save(db, d):
    db.execute('UPDATE season_duel SET a=?,b=?,status=?,acc=?,body=?,winner=?,done=?,rake=? WHERE id=?',
               (d['a'], d['b'], d['status'], d['acc'], json.dumps(d['body'], separators=(',', ':')), d['winner'], d['done'], d['rake'], d['id']))


def money(n):
    return season.money(n)


def name(db, c, u):
    return season.name_of(db, c, u)


def accusative(n):
    """A short Russian first name in the accusative case for «вызывает Влада»; anything else stays as it is."""
    if not re.fullmatch(r'[А-ЯЁ][а-яё]{1,20}', n or ''):
        return n
    if n[-1] in 'бвгджзклмнпрстфхцчшщ':
        return n + 'а'
    if n[-1] in 'йь':
        return n[:-1] + 'я'
    if n[-1] == 'а':
        return n[:-1] + ('у' if len(n) > 2 else 'а')
    if n[-1] == 'я':
        return n[:-1] + 'ю'
    return n


def held(db, c, u):
    """Rubles of u held in duel escrow right now (for the capital)."""
    return first(db, """SELECT coalesce(sum(stake),0) FROM season_duel WHERE c=? AND tour=0 AND
        ((a=? AND status IN ('open','ready','live')) OR (b=? AND status IN ('ready','live')))""", c, u, u)


def busy(db, c, u):
    return first(db, "SELECT id FROM season_duel WHERE c=? AND status IN ('ready','live') AND (a=? OR b=?)", c, u, u)


def post(db, c, did, text, src):
    """The challenge with its buttons goes to the group through the usual queue (server.report10, game 'duel')."""
    if src == 'app' and db.execute("SELECT 1 FROM club_quiet WHERE chat=? AND game='season'", (c,)).fetchone():
        return
    db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'duel',key,? FROM rooms WHERE chat=?", (f'[DUEL:{did}]{text}', c))


def edit(db, c, did, text):
    """Replace the group post of a challenge (buttons removed), if it was posted."""
    if first(db, 'SELECT msg FROM season_duel WHERE id=?', did):
        db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'duelx',key,? FROM rooms WHERE chat=?", (f'[DUEL:{did}]{text}', c))


def head(db, d):
    c = d['c']
    what = 'на снежную дуэль' + (' · Турнир дня, бесплатно' if d['tour'] else f' · {money(d["stake"])}')
    if d['b']:
        return f'❄ {name(db, c, d["a"])} вызывает {accusative(name(db, c, d["b"]))} {what}'
    return f'❄ {name(db, c, d["a"])} вызывает всех {what} · примет первый желающий'


def create(db, c, u, t, stake=None, target=None, tour=False, src='app'):
    import tourney
    need(season.member(db, c, u), 'Сначала открой клуб')
    if target is not None:
        target = str(target)
        need(target != u, 'Себя вызвать нельзя')
        need(season.member(db, c, target), 'Этот игрок ещё не заходил в клуб')
    if tour:
        need(tourney.open_now(t), 'Дуэльный круг Турнира дня идёт с 20:00 до 23:00')
        stake = 0
    else:
        need(type(stake) is int and MIN <= stake <= MAX, f'Ставка от {money(MIN)} до {money(MAX)}')
    need(first(db, "SELECT count(*) FROM season_duel WHERE c=? AND a=? AND status='open'", c, u) < OPEN_MAX,
         f'Открытых вызовов может быть не больше {OPEN_MAX}')
    last = first(db, 'SELECT max(t) FROM season_duel WHERE c=? AND a=? AND coalesce(b,\'\')=?', c, u, target or '')
    if last and t - last < COOLDOWN:
        need(False, f'Следующий вызов этому игроку через {COOLDOWN - (t - last)} с')
    if stake:
        bank.collect_user(db, c, u, t)       # an overdue debt is paid before any new spending
        need(first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u) >= stake, 'В кошельке не хватает ' + money(stake))
        bank.log(db, c, u, t, 'table', stake, -stake, 'Снежная дуэль · ставка в залог')
    did = db.execute('INSERT INTO season_duel(c,a,b,stake,tour,status,src,t,body) VALUES(?,?,?,?,?,?,?,?,?)',
                     (c, u, target, stake, int(bool(tour)), 'open', src, t, '{}')).lastrowid
    d = row(db, did)
    post(db, c, did, head(db, d) + f'\nВызов сгорит через {EXPIRE // 60} мин', src)
    return did


def refund(db, d, t, why):
    if d['stake'] and not d['tour']:
        bank.log(db, d['c'], d['a'], t, 'table', d['stake'], d['stake'], 'Снежная дуэль · ' + why)


def accept(db, c, u, t, did):
    need(type(did) is int, 'Выбери вызов')
    d = row(db, did)
    need(d and d['c'] == c, 'Вызов не найден')
    advance(db, d, t)
    need(d['status'] == 'open', 'Вызов уже закрыт' if d['status'] != 'expired' else 'Вызов сгорел: никто не принял за 10 минут')
    need(u != d['a'], 'Это твой вызов')
    need(d['b'] in (None, u), 'Вызов адресован другому игроку')
    need(season.member(db, c, u), 'Сначала открой клуб')
    need(not busy(db, c, u), 'Сначала доиграй текущую дуэль')
    need(not busy(db, c, d['a']), f'{name(db, c, d["a"])} сейчас в другой дуэли')
    if d['tour']:
        import tourney
        need(tourney.open_now(t), 'Дуэльный круг закрыт в 23:00')
    if d['stake']:
        bank.collect_user(db, c, u, t)
        need(first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u) >= d['stake'], 'В кошельке не хватает ' + money(d['stake']))
        bank.log(db, c, u, t, 'table', d['stake'], -d['stake'], 'Снежная дуэль · ставка')
    d.update(b=u, status='ready', acc=t, body=dict(ready={}, score={d['a']: 0, u: 0}, ice={d['a']: False, u: False},
                                                    rounds=[], round=0, picks={}))
    save(db, d)
    edit(db, c, did, head(db, d) + f'\n{name(db, c, u)} принял(а) вызов, дуэль идёт в клубе')
    return d


def decline(db, c, u, t, did):
    need(type(did) is int, 'Выбери вызов')
    d = row(db, did)
    need(d and d['c'] == c, 'Вызов не найден')
    advance(db, d, t)
    need(d['status'] == 'open', 'Вызов уже закрыт')
    if u == d['a']:
        d['status'] = 'cancelled'
        why, text = 'вызов отменён, ставка вернулась', 'Вызов отменён, ставка вернулась'
    else:
        need(d['b'] == u, 'Вызов не тебе')
        d['status'] = 'declined'
        why, text = 'вызов отклонён, ставка вернулась', 'Ты отказался(ась) от дуэли'
    d['done'] = t
    refund(db, d, t, why)
    save(db, d)
    edit(db, c, did, head(db, d) + ('\nВызов отменён' if d['status'] == 'cancelled' else f'\n{name(db, c, u)} отказался(ась)'))
    return text


def ready(db, c, u, t, did):
    d = mine(db, c, u, did)
    advance(db, d, t)
    if d['status'] == 'ready':
        d['body']['ready'][u] = t
        save(db, d)
        advance(db, d, t)
    return d


def mine(db, c, u, did):
    need(type(did) is int, 'Выбери дуэль')
    d = row(db, did)
    need(d and d['c'] == c and u in (d['a'], d['b']), 'Дуэль не найдена')
    return d


def pick(db, c, u, t, did, rnd, throw, dodge, ice=False):
    d = mine(db, c, u, did)
    advance(db, d, t)
    need(d['status'] == 'live', 'Дуэль ещё не началась' if d['status'] == 'ready' else 'Дуэль закончилась')
    b = d['body']
    need(rnd == b['round'], 'Раунд уже сменился')
    need(u not in b['picks'], 'Выбор в этом раунде уже сделан')
    need(type(throw) is int and type(dodge) is int and 0 <= throw < 3 and 0 <= dodge < 3, 'Выбери дорожки')
    need(type(ice) is bool, 'Проверь ледышку')
    need(not (ice and b['ice'][u]), 'Ледышка уже брошена')
    b['picks'][u] = dict(throw=throw, dodge=dodge, ice=ice, t=t, auto=False)
    save(db, d)
    advance(db, d, t)
    return d


def other(d, u):
    return d['b'] if u == d['a'] else d['a']


def advance(db, d, t):
    """Bring a duel up to time t: expiry, the start, overdue rounds (random lanes), the end. Saves when changed."""
    before = json.dumps([d['status'], d['body']], sort_keys=True)
    b = d['body']
    if d['status'] == 'open' and t >= d['t'] + EXPIRE:
        d.update(status='expired', done=d['t'] + EXPIRE)
        refund(db, d, t, 'вызов сгорел, ставка вернулась')
        save(db, d)
        edit(db, d['c'], d['id'], head(db, d) + '\nНикто не принял за 10 минут, ставка вернулась')
        return d
    if d['status'] == 'ready':
        both = all(q in b['ready'] for q in (d['a'], d['b']))
        if both or t >= d['acc'] + READY:
            at = max(b['ready'].values()) if both else d['acc'] + READY
            d['status'] = 'live'
            b.update(round=1, start=at + COUNTDOWN, picks={})
    while d['status'] == 'live':
        start = b['start']
        deadline = start + ROUND
        if len(b['picks']) == 2:
            at = max(start, max(x['t'] for x in b['picks'].values()))
            if at > t:
                break
        elif t >= deadline:
            for q in (d['a'], d['b']):
                if q not in b['picks']:
                    b['picks'][q] = dict(throw=rng.randrange(3), dodge=rng.randrange(3), ice=False, t=deadline, auto=True)
            at = deadline
        else:
            break
        resolve(d, at)
        n = len(b['rounds'])
        sa, sb = b['score'][d['a']], b['score'][d['b']]
        if n >= ROUNDS and sa != sb:
            finish(db, d, d['a'] if sa > sb else d['b'], at, t)
        elif n >= ROUNDS + SUDDEN:
            finish(db, d, None, at, t)
        else:
            b.update(round=n + 1, start=at + REVEAL, picks={})
    if json.dumps([d['status'], d['body']], sort_keys=True) != before:
        save(db, d)
    return d


def resolve(d, at):
    b = d['body']
    hits, ice = {}, {}
    for q in (d['a'], d['b']):
        mine_, theirs = b['picks'][q], b['picks'][other(d, q)]
        hit = mine_['throw'] == theirs['dodge']
        hits[q] = (2 if mine_['ice'] else 1) if hit else 0
        ice[q] = mine_['ice']
        if mine_['ice']:
            b['ice'][q] = True
        b['score'][q] += hits[q]
    b['rounds'].append(dict(n=len(b['rounds']) + 1, at=at, picks=b['picks'], hits=hits, ice=ice,
                            sudden=len(b['rounds']) >= ROUNDS))


def finish(db, d, winner, at, t):
    import tourney
    c, a, bb, stake = d['c'], d['a'], d['b'], d['stake']
    body = d['body']
    d.update(status='done', winner=winner, done=at)
    body['round'] = len(body['rounds'])
    score = f"{body['score'][winner]}:{body['score'][other(d, winner)]}" if winner else f"{body['score'][a]}:{body['score'][bb]}"
    pay = {a: 0, bb: 0}
    if stake and not d['tour']:
        pot = 2 * stake
        if winner:
            cut = bank.rake(pot, stake)
            d['rake'] = cut
            pay[winner] = pot - cut
            bank.to_fund(db, c, winner, t, 'rake', cut, f'Снежная дуэль · комиссия {bank.RAKE}%')
        else:
            pay = {a: stake, bb: stake}
        for q, n in pay.items():
            if n:
                bank.log(db, c, q, t, 'table', n, n, f'Снежная дуэль · {"выигрыш" if q == winner else "ничья, ставка назад"} · счёт {score}')
    body['pay'] = pay
    pts = None
    if d['tour']:
        pts = tourney.record_duel(db, c, d['id'], a, bb, winner, {q: name(db, c, q) for q in (a, bb)}, t)
        body['tourPts'] = pts
    elif stake >= SEASON_MIN:
        season.match(db, c, 'duel', d['id'], [a, bb], [winner] if winner else [], t)
        season.won(db, c, 'duel', d['id'], [winner] if winner else [], stake, t)
    save(db, d)
    season.post(db, c, line(db, d, score, pay, pts))


def line(db, d, score, pay, pts):
    """«Влад попал ледышкой и выиграл 3:1, +9 800 ₽»"""
    c, w = d['c'], d['winner']
    if not w:
        text = f'❄ Снежная дуэль {name(db, c, d["a"])} и {name(db, c, d["b"])}: ничья {score}'
        text += ', банк поделили' if d['stake'] and not d['tour'] else ''
    else:
        iced = any(r['ice'].get(w) and r['hits'].get(w) for r in d['body']['rounds'])
        text = f'❄ {name(db, c, w)} {"попал(а) ледышкой и " if iced else ""}выиграл(а) снежную дуэль у {name(db, c, other(d, w))} {score}'
        if d['stake'] and not d['tour']:
            text += f', +{money(pay[w])}'
    if d['tour']:
        text += ' · Турнир дня, ' + ('дуэльный круг: ' + ', '.join(f'{name(db, c, q)} +{n}' for q, n in pts.items()) if pts else 'эта пара уже встречалась сегодня, в зачёт не идёт')
    return text


# ---------------------------------------------------------------- views

def state(db, d, u, t):
    b = d['body']
    c = d['c']
    me = u if u in (d['a'], d['b']) else None
    opp = other(d, u) if me and d['b'] else None
    out = dict(id=d['id'], status=d['status'], a=d['a'], b=d['b'], aName=name(db, c, d['a']), bName=name(db, c, d['b']) if d['b'] else None,
               me=me, opp=opp, oppName=name(db, c, opp) if opp else None, stake=d['stake'], tour=bool(d['tour']),
               pot=2 * d['stake'], rake=bank.rake(2 * d['stake'], d['stake']), rakePct=bank.RAKE, prize=2 * d['stake'] - bank.rake(2 * d['stake'], d['stake']),
               t=d['t'], expires=d['t'] + EXPIRE if d['status'] == 'open' else None, src=d['src'], open=d['b'] is None,
               winner=d['winner'], winnerName=name(db, c, d['winner']) if d['winner'] else None,
               canAccept=d['status'] == 'open' and u != d['a'] and d['b'] in (None, u),
               canDecline=d['status'] == 'open' and u == d['b'], canCancel=d['status'] == 'open' and u == d['a'],
               seasonCounts=d['stake'] >= SEASON_MIN and not d['tour'], now=t)
    if d['status'] in ('ready', 'live', 'done'):
        rounds = len(b['rounds'])
        cur = b.get('round', 0)
        start = b.get('start')
        out.update(round=cur, rounds=ROUNDS, of=ROUNDS + (SUDDEN if rounds >= ROUNDS or cur > ROUNDS else 0), sudden=cur > ROUNDS,
                   score=b['score'], ice={q: dict(used=v) for q, v in b['ice'].items()},
                   history=b['rounds'], ready=b.get('ready', {}), readyBy=(d['acc'] or 0) + READY,
                   pay=b.get('pay'), tourPts=b.get('tourPts'))
        if d['status'] == 'live':
            out.update(start=start, deadline=start + ROUND, left=max(0, round(start + ROUND - t, 1)),
                       countdown=max(0, round(start - t, 1)),
                       picked={q: q in b['picks'] for q in (d['a'], d['b'])},
                       myPick={k: v for k, v in b['picks'][me].items() if k in ('throw', 'dodge', 'ice')} if me in b['picks'] else None)
        if me:
            out.update(myScore=b['score'][me], oppScore=b['score'].get(opp, 0), myIce=b['ice'][me], oppIce=b['ice'].get(opp, False))
    ops = {}
    if out['canAccept']:
        ops['accept'] = 'Принять'
    if out['canDecline']:
        ops['decline'] = 'Отказаться'
    if out['canCancel']:
        ops['cancel'] = 'Отменить вызов'
    if d['status'] == 'ready' and me and me not in b.get('ready', {}):
        ops['ready'] = 'Я готов'
    if d['status'] == 'live' and me and me not in b['picks']:
        ops['pick'] = 'Готово'
    out['ops'] = ops
    return out


def refresh(db, c, t):
    """Advance every duel of the club that is not finished (expiry, starts, rounds that ran out)."""
    for did, in db.execute("SELECT id FROM season_duel WHERE c=? AND status IN ('open','ready','live') ORDER BY id", (c,)).fetchall():
        advance(db, row(db, did), t)


def tick(db, c, t):
    refresh(db, c, t)


def view(db, c, u, t, did=None):
    import tourney
    refresh(db, c, t)
    current = None
    if type(did) is int:
        d = row(db, did)
        need(d and d['c'] == c, 'Дуэль не найдена')
        current = state(db, d, u, t)
    else:
        live = busy(db, c, u)
        if live:
            current = state(db, row(db, live), u, t)
    def listed(sql, *args):
        return [state(db, row(db, i), u, t) for i, in db.execute(sql, args).fetchall()]
    incoming = listed("SELECT id FROM season_duel WHERE c=? AND status='open' AND b=? ORDER BY id DESC", c, u)
    public = listed("SELECT id FROM season_duel WHERE c=? AND status='open' AND b IS NULL AND a<>? ORDER BY id DESC", c, u)
    mine_ = listed("SELECT id FROM season_duel WHERE c=? AND status='open' AND a=? ORDER BY id DESC", c, u)
    recent = listed("SELECT id FROM season_duel WHERE c=? AND status='done' AND (a=? OR b=?) ORDER BY id DESC LIMIT 10", c, u, u)
    people = [dict(id=x, name=n) for x, n in db.execute('SELECT u,n FROM b11_user WHERE c=? AND u<>? ORDER BY n', (c, u))]
    return dict(duel=current, incoming=incoming, open=public, mine=mine_, recent=recent, people=people,
                wallet=first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u), tourOpen=tourney.open_now(t),
                rules=dict(min=MIN, max=MAX, round=ROUND, rounds=ROUNDS, sudden=SUDDEN, ready=READY, countdown=COUNTDOWN,
                           reveal=REVEAL, expire=EXPIRE, openMax=OPEN_MAX, cooldown=COOLDOWN, rake=bank.RAKE, seasonMin=SEASON_MIN,
                           pairCap=season.PAIR_CAP, lanes=list(LANES), laneNames=list(LANE_NAMES), toy=season.WIN_TOY,
                           tour=dict(win=tourney.DUEL_WIN, tie=tourney.DUEL_TIE, best=tourney.DUEL_BEST)),
                limits=dict(open=len(mine_), max=OPEN_MAX))


ACTS = ('view', 'challenge', 'accept', 'decline', 'cancel', 'ready', 'pick')


def api(db, c, u, a, t):
    """op 'duel' of /table (home): act view|challenge|accept|decline|cancel|ready|pick."""
    act = a.get('act', 'view')
    need(act in ACTS, 'Неизвестное действие')
    did = a.get('id')
    receipt = None
    if act == 'challenge':
        did = create(db, c, u, t, a.get('stake'), a.get('to'), bool(a.get('tour')), 'app')
        receipt = 'Вызов отправлен'
    elif act == 'accept':
        accept(db, c, u, t, did)
        receipt = 'Дуэль принята'
    elif act in ('decline', 'cancel'):
        receipt = decline(db, c, u, t, did)
    elif act == 'ready':
        ready(db, c, u, t, did)
    elif act == 'pick':
        pick(db, c, u, t, did, a.get('round'), a.get('throw'), a.get('dodge'), a.get('ice', False))
    out = view(db, c, u, t, did if type(did) is int else None)
    if receipt:
        out['receipt'] = receipt
    return out


# ---------------------------------------------------------------- the group command

COMMAND = re.compile(r'^/(?:дуэль|duel)(?:@(\w+))?(?:\s+(.*))?$', re.I | re.S)


def seen(db, c, u, nick):
    """Remember @nick → user id from group messages, so «/дуэль 5000 @nick» can find the player."""
    if nick:
        db.execute('INSERT INTO season_handle VALUES(?,?,?,?) ON CONFLICT(c,nick) DO UPDATE SET u=excluded.u,t=excluded.t',
                   (c, nick.lower(), str(u), int(time.time())))


def parse(text):
    """'/дуэль 5 000 @vlad' -> (stake or None, nick or None, tour flag). None when the text is not the command."""
    m = COMMAND.match((text or '').strip())
    if not m:
        return None
    rest = m[2] or ''
    nick = re.search(r'@(\w{3,32})', rest)
    tour = bool(re.search(r'(?:^|\s)(?:турнир|tour)(?:\s|$)', rest, re.I))
    digits = re.sub(r'@\w+', ' ', rest)
    num = re.search(r'\d[\d \u00a0]*', digits)
    stake = int(re.sub(r'\D', '', num[0])) if num else None
    if num and re.search(r'\d\s*(?:к|k)\b', digits, re.I):
        stake *= 1000
    return dict(stake=stake, nick=nick[1] if nick else None, tour=tour, bot=m[1])


def command(db, c, m):
    """A «/дуэль» message in the group. Returns the reply text, or '' when the challenge was posted."""
    p = parse(m.get('text', ''))
    if p is None:
        return None
    u = str(m.get('from', {}).get('id', ''))
    if not season.member(db, c, u):
        return 'Сначала открой клуб: /club'
    target = None
    reply = (m.get('reply_to_message') or {}).get('from') or {}
    for e in m.get('entities') or ():
        if e.get('type') == 'text_mention' and e.get('user', {}).get('id') and not e['user'].get('is_bot'):
            target = str(e['user']['id'])
    if target is None and p['nick']:
        target = first(db, 'SELECT u FROM season_handle WHERE c=? AND nick=?', c, p['nick'].lower()) or None
        if not target:
            return f'Не знаю @{p["nick"]} в клубе. Ответь командой на его сообщение'
    if target is None and reply.get('id') and not reply.get('is_bot') and str(reply['id']) != u:
        target = str(reply['id'])
    if not p['tour'] and p['stake'] is None:
        return f'Напиши ставку: /дуэль 5000 · от {money(MIN)} до {money(MAX)}. Ответом на сообщение или с @ником, без ника вызов открытый'
    try:
        create(db, c, u, int(time.time()), p['stake'], target, p['tour'], 'group')
    except ValueError as e:
        return str(e)
    return ''


def callback(db, c, u, data):
    """'duel:no:<id>' from the challenge's «Отказаться» button. Returns the alert text."""
    m = re.fullmatch(r'duel:no:(\d+)', data or '')
    if not m:
        return 'Кнопка устарела'
    try:
        return decline(db, c, str(u), int(time.time()), int(m[1]))
    except ValueError as e:
        return str(e)
