"""Турнир дня: a free evening tournament across 21, Poker, Durak, Uno and (since the New Year season) Мешок.

Every evening 20:00–23:00 Moscow time the tables of these four games run in tournament mode:
players play on tournament chips, the wallet is never touched. Each finished match gives place points
(1st 5, 2nd 3, 3rd 1); only matches of three or more players count. Per game only the three best matches count, and every game played at least once
adds a variety bonus of 3. At 23:00 the bot posts the table to the group and pays 25 000 / 12 000 / 8 000
from the club fund to the top three among players who played at least two different games.
Дуэльный круг (since the New Year season): free Снежные дуэли on tournament snowballs 20:00–23:00. Only the first
duel with each opponent in an evening counts: a win 2 points, a tie 1 each; a player's best 2 duels count (at most 4).
Duels give no variety bonus and do not count toward the two different table games a prize needs.
Tied totals share the prizes of the places they hold. No new money is created: prizes only leave the fund,
and if the fund is short it pays what it has.
"""
import json
import time
from datetime import datetime

import bank

GAMES = {'21': '21', 'poker': 'Покер', 'durak': 'Дурак', 'uno': 'Уно', 'bag': 'Мешок'}
OPEN, CLOSE = 20, 23          # Moscow hours: tables count matches from 20:00 to 22:59:59
POINTS = (5, 3, 1)            # 1st, 2nd and 3rd place in a match
BEST = 3                      # matches that count per game
VARIETY = 3                   # bonus per game played at least once
PRIZES = (25000, 12000, 8000)
MIN_GAMES = 2                 # different games needed to take a prize
MIN_PLAYERS = 3               # a tournament match needs at least three players, so two friends cannot farm points
CHIPS = {'21': 100, 'durak': 100, 'poker': 1000, 'bag': 1000}   # tournament stack per match, never money
DUEL = 'duel'                 # Дуэльный круг rows in tour_result
DUEL_WIN, DUEL_TIE, DUEL_BEST = 2, 1, 2


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS tour_result(c INTEGER,d TEXT,g TEXT,rev INTEGER,u TEXT,name TEXT,place INTEGER,pts INTEGER,t INTEGER,
        PRIMARY KEY(c,d,g,rev,u));
    CREATE TABLE IF NOT EXISTS tour_day(c INTEGER,d TEXT,t INTEGER,body TEXT,PRIMARY KEY(c,d));
    """)


def moment(t=None):
    return datetime.fromtimestamp(time.time() if t is None else t, bank.MSK)


def open_now(t=None):
    return OPEN <= moment(t).hour < CLOSE


def day(t=None):
    return moment(t).date().isoformat()


def closes(t=None):
    """Unix time when today's window closes."""
    m = moment(t)
    return int(m.replace(hour=CLOSE, minute=0, second=0, microsecond=0).timestamp())


def opens(t=None):
    """Unix time of the next (or current) window start."""
    m = moment(t)
    start = m.replace(hour=OPEN, minute=0, second=0, microsecond=0)
    if m.hour >= CLOSE:
        start = datetime.fromtimestamp(start.timestamp() + 86400, bank.MSK)
    return int(start.timestamp())


def places(groups):
    """Competition ranking: [[a],[b,c],[d]] -> a 1st, b and c 2nd, d 4th."""
    out, seen = {}, 0
    for group in groups:
        for u in group:
            out[u] = seen + 1
        seen += len(group)
    return out


def score(place):
    return POINTS[place - 1] if place and place <= len(POINTS) else 0


def ranked(players, value):
    """Groups of players by value, highest first; equal values share a place."""
    groups = []
    for u in sorted(players, key=lambda q: -value[q]):
        if groups and value[groups[-1][0]] == value[u]:
            groups[-1].append(u)
        else:
            groups.append([u])
    return groups


def club_groups(s):
    """Finishing order of a club table match: list of groups, best first. Players outside the groups take no place."""
    k, ps = s['k'], s['ps']
    if k == 'durak':
        if not s.get('winners'):
            return []                      # a draw: nobody places
        if s.get('teams10'):
            return [list(s['winners']), [q for q in ps if q not in s['winners']]]
        return [[q] for q in s['out']] + ([[s['loser']]] if s.get('loser') else [])
    if k == 'poker':
        return ranked(ps, s['paid'])
    if k == '21':
        # Everyone plays against the bank: only players who beat it or tied with it place, by chips won.
        return ranked([q for q in ps if s['paid'][q] > 0], s['paid'])
    if k == 'bag':
        import bag
        return bag.groups(s)
    return []


def uno_groups(s):
    if s.get('mode') == 'duo':
        return [list(s['winners']), [q for q in s['players'] if q not in s['winners']]]
    return [[q] for q in s['places']]


def record(db, c, g, rev, players, groups, names, t=None):
    """Store one finished tournament match. Returns {uid: points} or None when it does not count."""
    t = int(time.time() if t is None else t)
    d = day(t)
    import season   # a free tournament match is still a table match for the New Year season
    season.match(db, c, g, rev, players, groups[0] if groups else [], t)
    if g not in GAMES or len(set(players)) < MIN_PLAYERS or not open_now(t):
        return None
    if db.execute('SELECT 1 FROM tour_day WHERE c=? AND d=?', (c, d)).fetchone():
        return None
    where = places(groups)
    got = {}
    for u in players:
        place = where.get(u, 0)
        got[u] = score(place)
        db.execute('INSERT OR IGNORE INTO tour_result VALUES(?,?,?,?,?,?,?,?,?)',
                   (c, d, g, rev, u, names.get(u, 'Игрок'), place, got[u], t))
    season.tour_match(db, c, players, t)
    return got


def record_duel(db, c, rev, a, b, winner, names, t=None):
    """One finished tournament duel (Дуэльный круг). Returns {uid: points} or None when it does not count:
    after 23:00, after the evening was settled, or when the two already met in a tournament duel this evening."""
    t = int(time.time() if t is None else t)
    d = day(t)
    if a == b or not open_now(t) or db.execute('SELECT 1 FROM tour_day WHERE c=? AND d=?', (c, d)).fetchone():
        return None
    if db.execute("""SELECT 1 FROM tour_result x JOIN tour_result y ON y.c=x.c AND y.d=x.d AND y.g=x.g AND y.rev=x.rev
                     WHERE x.c=? AND x.d=? AND x.g=? AND x.u=? AND y.u=?""", (c, d, DUEL, a, b)).fetchone():
        return None
    got = {a: DUEL_TIE, b: DUEL_TIE} if winner is None else {u: DUEL_WIN if u == winner else 0 for u in (a, b)}
    for u in (a, b):
        place = 1 if winner in (None, u) else 2
        db.execute('INSERT OR IGNORE INTO tour_result VALUES(?,?,?,?,?,?,?,?,?)',
                   (c, d, DUEL, rev, u, names.get(u, 'Игрок'), place, got[u], t))
    return got


def why_not(players):
    """Why a finished tournament match gave no points, for the table log and the group post."""
    if len(set(players)) < MIN_PLAYERS:
        return f'меньше {MIN_PLAYERS} игроков, в зачёт не идёт'
    return 'партия закончилась после 23:00, в зачёт не идёт'


def standings(db, c, d):
    people = {}
    for u, name, g, pts in db.execute('SELECT u,name,g,pts FROM tour_result WHERE c=? AND d=? ORDER BY t', (c, d)):
        x = people.setdefault(u, dict(u=u, name=name, games={}, matches=0, duels=[]))
        x['name'] = name
        if g == DUEL:
            x['duels'].append(pts)
            continue
        x['games'].setdefault(g, []).append(pts)
        x['matches'] += 1
    rows = []
    for x in people.values():
        best = {g: sum(sorted(v, reverse=True)[:BEST]) for g, v in x['games'].items()}
        bonus = VARIETY * len(x['games'])
        duel = sum(sorted(x['duels'], reverse=True)[:DUEL_BEST])
        rows.append(dict(u=x['u'], name=x['name'], best=best, played={g: len(v) for g, v in x['games'].items()},
                         matches=x['matches'], bonus=bonus, total=sum(best.values()) + bonus + duel,
                         duel=dict(points=duel, played=len(x['duels']), counted=min(len(x['duels']), DUEL_BEST),
                                   wins=x['duels'].count(DUEL_WIN), max=DUEL_WIN * DUEL_BEST),
                         eligible=len(x['games']) >= MIN_GAMES))
    rows.sort(key=lambda r: (-r['eligible'], -r['total'], r['name']))
    return rows


def prizes(rows):
    """{uid: prize} for eligible rows (sorted best first). A tie shares the prizes of the places it covers."""
    rows = [r for r in rows if r['eligible']]
    out, i = {}, 0
    while i < len(rows) and i < len(PRIZES):
        j = i
        while j < len(rows) and rows[j]['total'] == rows[i]['total']:
            j += 1
        pool, n = sum(PRIZES[i:j]), j - i
        for k, r in enumerate(rows[i:j]):
            out[r['u']] = pool // n + (k < pool % n)
        i = j
    return out


def money(n):
    return f'{n:,}'.replace(',', ' ') + ' ₽'


def line(r):
    parts = [f"{GAMES[g]} {r['best'][g]}" for g in GAMES if g in r['best']]
    if r.get('duel', {}).get('points'):
        parts.append(f"дуэли {r['duel']['points']}")
    return ', '.join(parts) + f" · бонус {r['bonus']}"


def settle_day(db, c, d, t):
    if not db.execute('INSERT OR IGNORE INTO tour_day(c,d,t) VALUES(?,?,?)', (c, d, t)).rowcount:
        return None
    rows = standings(db, c, d)
    if not rows:
        return None
    want = prizes(rows)
    fund = max(0, bank.fund_total(db, c))
    paid = {}
    order = [r for r in rows if r['u'] in want]
    for r in order:
        n = min(want[r['u']], fund)
        if n <= 0:
            continue
        place = 1 + sum(1 for x in order if x['total'] > r['total'])
        label = f'Турнир дня · {d[8:10]}.{d[5:7]} · {place} место'
        bank.ensure(db, c, r['u'], r['name'])
        db.execute("INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?,?,?,'tour',?,?)", (c, r['u'], t, -n, label))
        bank.log(db, c, r['u'], t, 'game', n, n, label)
        fund -= n
        paid[r['u']] = n
    import season   # participation and podium snowflakes; the club tree at 50% doubles the bank from the fund
    extra = season.tour_day(db, c, d, t, rows, paid)
    lines = [f'🏆 Турнир дня · {d[8:10]}.{d[5:7]} · итоги']
    eligible = [r for r in rows if r['eligible']]
    for i, r in enumerate(eligible[:10]):
        place = 1 + sum(1 for x in eligible if x['total'] > r['total'])
        prize = f' · +{money(paid[r["u"]] + extra.get(r["u"], 0))}' if paid.get(r['u']) else ''
        lines.append(f"{place}. {r['name']} · {r['total']} очк. ({line(r)}){prize}")
    rest = [r for r in rows if not r['eligible']]
    if rest:
        lines.append('Без призов, сыграли одну игру: ' + ', '.join(f"{r['name']} {r['total']}" for r in rest[:10]))
    total, wanted = sum(paid.values()), sum(want.values())
    if wanted and total < wanted:
        lines.append(f'В Фонде клуба хватило на {money(total)} из {money(wanted)}. Призы выплачены по местам, сверху вниз.')
    elif total:
        lines.append(f'Призы {money(total)} из Фонда клуба уже в кошельках.')
    if extra:
        lines.append(f'🎄 Ёлка клуба удвоила банк: ещё {money(sum(extra.values()))} из Фонда клуба.')
    elif not eligible:
        lines.append('Призов нет: никто не сыграл в двух разных играх.')
    body = dict(rows=rows, paid=paid, want=want, extra=extra)
    db.execute('UPDATE tour_day SET body=? WHERE c=? AND d=?', (json.dumps(body, ensure_ascii=False), c, d))
    if not db.execute("SELECT 1 FROM club_quiet WHERE chat=? AND game='tour'", (c,)).fetchone():
        db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'home',key,? FROM rooms WHERE chat=?",
                   ('\n'.join(lines)[:3800], c))
    return body


def tick(db, t=None):
    """Settle every finished evening: today's after 23:00, and any earlier day that was missed."""
    t = int(time.time() if t is None else t)
    today = day(t)
    due = db.execute("""SELECT DISTINCT r.c,r.d FROM tour_result r
        WHERE NOT EXISTS(SELECT 1 FROM tour_day x WHERE x.c=r.c AND x.d=r.d) ORDER BY r.d""").fetchall()
    done = 0
    for c, d in due:
        if d < today or (d == today and moment(t).hour >= CLOSE):
            settle_day(db, c, d, t)
            done += 1
    return done


def info(db, c, u, t=None):
    """What the club screen shows: window, prizes, today's table and my points."""
    t = int(time.time() if t is None else t)
    d = day(t)
    rows = standings(db, c, d)
    settled = db.execute('SELECT body FROM tour_day WHERE c=? AND d=?', (c, d)).fetchone()
    paid = json.loads(settled[0]).get('paid', {}) if settled and settled[0] else {}
    me = next((r for r in rows if r['u'] == u), None)
    return dict(open=open_now(t), day=d, closes=closes(t), opens=opens(t), settled=bool(settled),
                prizes=list(PRIZES), points=list(POINTS), best=BEST, variety=VARIETY, minGames=MIN_GAMES, minPlayers=MIN_PLAYERS,
                games=GAMES, fund=bank.fund_total(db, c), rows=rows[:20], me=me, paid=paid,
                want=prizes(rows), duel=dict(win=DUEL_WIN, tie=DUEL_TIE, best=DUEL_BEST, max=DUEL_WIN * DUEL_BEST,
                                             firstOnly=True, variety=False, eligibility=False),
                double=season_double(db, c, d), updated=t)


def season_double(db, c, d):
    """Новогодний сезон: the club tree at 50% doubles this evening's bank (paid on top from the fund)."""
    try:
        import season
        return season.tour_double(db, c, d)
    except Exception:
        return False
