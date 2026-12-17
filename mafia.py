"""Mafia for the club: hidden roles, night actions in the app, open day vote. Pure state functions; club.py stores and serves them."""
import time

from game import rng

ROLES = {'maf': 'Мафия', 'doc': 'Доктор', 'com': 'Комиссар', 'civ': 'Мирный'}
NIGHT = 45          # seconds for night actions when the timer is on
DAY_TIMERS = [0, 60, 120, 180, 300]
DAY = 180


def say(s, text):
    s['log'] = (s['log'] + [text])[-36:]


def news(s, text):
    """A line for the room log that the bot also posts to the group chat."""
    say(s, text)
    s.setdefault('_news', []).append(text)


def deal(n):
    mafia = 1 if n <= 6 else 2 if n <= 9 else 3
    roles = ['maf'] * mafia + ['doc'] + (['com'] if n >= 5 else [])
    roles += ['civ'] * (n - len(roles))
    rng.shuffle(roles)
    return roles


def alive(s):
    return [q for q in s['ps'] if q not in s['dead']]


def team(s, role):
    return [q for q in alive(s) if s['_roles'][q] == role]


def start(s):
    s.update(_roles=dict(zip(s['ps'], deal(len(s['ps'])))), dead=[], reveal={}, night=0, lynch={}, turn=None,
             _checks={}, _lastheal=None, _selfheal=False)
    say(s, 'Роли розданы. Посмотри свою карту')
    begin_night(s)


def limit(s):
    return s.get('timer10', DAY)


def begin_night(s):
    s['night'] += 1
    s.update(stage='night', lynch={}, _night=dict(kill={}, heal=None, check=None))
    s['until'] = time.time() + NIGHT if limit(s) else None
    say(s, f'Ночь {s["night"]}. Город засыпает')


def begin_day(s):
    s.update(stage='day', lynch={})
    s['until'] = time.time() + limit(s) if limit(s) else None


def night_done(s):
    n = s['_night']
    return (all(q in n['kill'] for q in team(s, 'maf'))
            and (not team(s, 'doc') or n['heal'] is not None)
            and (not team(s, 'com') or n['check'] is not None
                 or not [q for q in alive(s) if q != team(s, 'com')[0] and q not in s['_checks'].get(team(s, 'com')[0], {})]))


def winner(s):
    bad = len(team(s, 'maf'))
    good = len(alive(s)) - bad
    if not bad:
        return 'town'
    if bad >= good:
        return 'maf'
    return None


def finish(s, side):
    winners = [q for q in s['ps'] if (s['_roles'][q] == 'maf') == (side == 'maf')]
    s.update(phase='done', winners=winners, turn=None, paid=dict.fromkeys(s['ps'], 0), loser=None, until=None,
             side=side, reveal=dict(s['_roles']))
    news(s, ('Мафия захватила город' if side == 'maf' else 'Город победил мафию') + ' · ' + ', '.join(s['names'][q] for q in winners))


def kill(s, q, how):
    s['dead'].append(q)
    s['reveal'][q] = s['_roles'][q]
    news(s, how + ' ' + s['names'][q] + ' · ' + ROLES[s['_roles'][q]].lower())


def end_night(s):
    n = s['_night']
    picks = [n['kill'][q] for q in team(s, 'maf') if n['kill'].get(q)]
    target = None
    if picks:
        top = max(picks.count(x) for x in picks)
        target = rng.choice(sorted({x for x in picks if picks.count(x) == top}))
    com = team(s, 'com')
    if com and n['check']:
        s['_checks'].setdefault(com[0], {})[n['check']] = s['_roles'][n['check']] == 'maf'
    s['_lastheal'] = n['heal']
    if n['heal'] and team(s, 'doc') and n['heal'] == team(s, 'doc')[0]:
        s['_selfheal'] = True
    if target and target == n['heal']:
        news(s, f'Утро {s["night"]}. Мафия выбрала жертву, но доктор успел. Все живы')
    elif target:
        kill(s, target, f'Утро {s["night"]}. Жертва мафии —')
    else:
        news(s, f'Утро {s["night"]}. Ночь прошла спокойно')
    side = winner(s)
    if side:
        return finish(s, side)
    begin_day(s)


def end_day(s):
    votes = [v for q, v in s['lynch'].items() if q in alive(s)]
    counts = {x: votes.count(x) for x in set(votes) if x != 'skip'}
    top = max(counts.values(), default=0)
    leaders = [x for x, c in counts.items() if c == top]
    skip = votes.count('skip') + len(alive(s)) - len(votes)
    if len(leaders) == 1 and top > skip:
        kill(s, leaders[0], f'День {s["night"]}. Решение города — казнь:')
    else:
        news(s, f'День {s["night"]}. Город не договорился, никто не казнён')
    side = winner(s)
    if side:
        return finish(s, side)
    begin_night(s)


def due(s, now):
    return s['phase'] == 'game' and s.get('until') is not None and now >= s['until']


def ops(s, p):
    """Moves for one player. Night moves are shown only to the role that has them."""
    if p not in alive(s):
        return {}
    role = s['_roles'][p]
    out = {}
    if s['stage'] == 'night':
        n = s['_night']
        if role == 'maf' and p not in n['kill']:
            out.update({'kill:' + q: 'Убить' for q in alive(s) if s['_roles'][q] != 'maf'})
        if role == 'doc' and n['heal'] is None:
            out.update({'heal:' + q: 'Лечить' for q in alive(s)
                        if q != s['_lastheal'] and (q != p or not s['_selfheal'])})
        if role == 'com' and n['check'] is None:
            seen = s['_checks'].get(p, {})
            out.update({'check:' + q: 'Проверить' for q in alive(s) if q != p and q not in seen})
    else:
        mine = s['lynch'].get(p)
        out.update({'lynch:' + q: 'Голос' for q in alive(s) if q != p and q != mine})
        if mine != 'skip':
            out['skip'] = 'Никого не казнить'
    return out


def go(s, p, op, a):
    if op == 'tick':
        return end_night(s) if s['stage'] == 'night' else end_day(s)
    kind, _, q = op.partition(':')
    n = s.get('_night')
    if kind == 'kill':
        n['kill'][p] = q
    elif kind == 'heal':
        n['heal'] = q
    elif kind == 'check':
        n['check'] = q
    elif kind == 'lynch':
        s['lynch'][p] = q
        say(s, s['names'][p] + ' → ' + s['names'][q])
    elif kind == 'skip':
        s['lynch'][p] = 'skip'
        say(s, s['names'][p] + ' · против казни')
    if s['stage'] == 'night' and night_done(s):
        end_night(s)
    elif s['stage'] == 'day' and all(q in s['lynch'] for q in alive(s)):
        end_day(s)


def view(s, p, v):
    roles = s['_roles']
    if s['phase'] == 'done':
        v['roles'] = roles
        return v
    if p not in roles:
        return v
    role = roles[p]
    v['role'] = role
    if role == 'maf':
        v['team'] = [q for q in s['ps'] if roles[q] == 'maf']
        if s['stage'] == 'night':
            v['picks'] = s['_night']['kill']
    if role == 'com':
        v['checks'] = s['_checks'].get(p, {})
    if s['stage'] == 'night':
        n = s['_night']
        v['acted'] = {'maf': p in n['kill'], 'doc': n['heal'] is not None, 'com': n['check'] is not None}.get(role, True)
        if role == 'doc':
            v['healed'] = n['heal']
        if role == 'com':
            v['checked'] = n['check']
    return v
