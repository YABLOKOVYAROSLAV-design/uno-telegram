"""Мешок Деда Мороза: a club table for 3–6 players (Новогодний сезон, волна 2).

Everyone puts the stake into the pot. Players draw tokens from one shared bag in seat order, one token a turn,
or say «Хватит» and keep their points to the end. The bag has 34 tokens: 20 gifts (1×4, 2×5, 3×4, 4×3, 5×2, 8×2),
4 gold stars (double the points collected so far), 2 mittens (save the holder from one coal, a player holds at
most one) and 8 coal (the player burns). The match ends when everybody has stopped or burned, or the bag is empty.
The pot goes to the highest score among the players who did not burn; equal scores split it. When everybody burned,
the pot goes to whoever had the most points right before burning.

The bag order is drawn by the server (game.rng, a SystemRandom) at the start and is never sent to the client:
the view shows only how many gifts, stars, mittens and coal are left. A turn lasts 20 seconds; when it runs out
the server says «Хватит» for the player (club.timeout). The table state lives in club_tables like every other
table, so a reconnect simply reads it again.
"""
from game import rng

NAME = 'Мешок Деда Мороза'
GIFTS = {1: 4, 2: 5, 3: 4, 4: 3, 5: 2, 8: 2}
STARS, MITTENS, COAL = 4, 2, 8
SIZE = sum(GIFTS.values()) + STARS + MITTENS + COAL      # 34
STAKES = [500, 1000, 2500, 5000, 10000, 25000]
TURN = 20


def tokens():
    """The full bag, unshuffled: 'g1'..'g8' gifts, 'star', 'mitt', 'coal'."""
    out = []
    for n, k in GIFTS.items():
        out += ['g%d' % n] * k
    return out + ['star'] * STARS + ['mitt'] * MITTENS + ['coal'] * COAL


def start(s):
    bag = tokens()
    rng.shuffle(bag)
    ps = s['ps']
    first = ps[s.get('button', 0) % len(ps)]
    s.update(_bag=bag, scores={q: 0 for q in ps}, state={q: 'play' for q in ps}, mitten={q: False for q in ps},
             before={}, draws={q: [] for q in ps}, last=None, turn=first, size=SIZE)


def playing(s):
    return [q for q in s['ps'] if s['state'][q] == 'play']


def counts(bag):
    gifts = sum(1 for x in bag if x[0] == 'g')
    return dict(gifts=gifts, stars=bag.count('star'), mittens=bag.count('mitt'), coal=bag.count('coal'), left=len(bag), size=SIZE,
                values={str(n): bag.count('g%d' % n) for n in GIFTS})


def chance(bag):
    """Chance in percent (one decimal) that the next token is coal."""
    return round(bag.count('coal') * 100 / len(bag), 1) if bag else 0.0


def ops(s, p):
    return {'draw': 'Тянуть', 'stand': 'Хватит'} if p == s['turn'] and s['state'].get(p) == 'play' else {}


def go(s, p, op, a):
    names = s['names']
    if op == 'draw':
        tok = s['_bag'].pop()
        before = s['scores'][p]
        saved = lost = False
        if tok[0] == 'g':
            s['scores'][p] += int(tok[1:])
            text = f'{names[p]} · подарок +{tok[1:]}'
        elif tok == 'star':
            s['scores'][p] *= 2
            text = f'{names[p]} · золотая звезда ×2'
        elif tok == 'mitt':
            if s['mitten'][p]:
                lost = True
                text = f'{names[p]} · вторая варежка, держать можно одну'
            else:
                s['mitten'][p] = True
                text = f'{names[p]} · варежка в руке'
        else:
            if s['mitten'][p]:
                s['mitten'][p] = False
                saved = True
                text = f'{names[p]} · уголь, спасла варежка'
            else:
                s['state'][p] = 'burn'
                s['before'][p] = s['scores'][p]
                text = f'{names[p]} · уголь, сгорел на {s["scores"][p]}'
        s['draws'][p].append(tok)
        s['last'] = dict(p=p, token=tok, value=int(tok[1:]) if tok[0] == 'g' else 0, was=before, score=s['scores'][p],
                         saved=saved, lost=lost, burned=s['state'][p] == 'burn')
    else:
        s['state'][p] = 'stop'
        s['last'] = dict(p=p, token=None, stand=True, score=s['scores'][p])
        text = f'{names[p]} · хватит на {s["scores"][p]}'
    s['log'] = (s['log'] + [text])[-36:]
    advance(s, p)


def advance(s, p):
    if not s['_bag']:
        for q in playing(s):
            s['state'][q] = 'stop'
        if playing(s) == [] and s['phase'] == 'game':
            s['log'] = (s['log'] + ['Мешок опустел'])[-36:]
    left = playing(s)
    if not left:
        return end(s)
    ps = s['ps']
    i = ps.index(p)
    s['turn'] = next(q for q in ps[i + 1:] + ps[:i + 1] if q in left)


def winners(s):
    ps = s['ps']
    alive = [q for q in ps if s['state'][q] != 'burn']
    if alive:
        top = max(s['scores'][q] for q in alive)
        return [q for q in alive if s['scores'][q] == top]
    top = max(s['before'][q] for q in ps)
    return [q for q in ps if s['before'][q] == top]


def end(s):
    win = winners(s)
    pot = s['stake'] * len(s['ps'])
    paid = dict.fromkeys(s['ps'], 0)
    for i, q in enumerate(win):
        paid[q] += pot // len(win) + (i < pot % len(win))
    s.update(phase='done', winners=win, turn=None, paid=paid, loser=None)
    s['log'] = (s['log'] + ['Победа · ' + ', '.join(s['names'][q] for q in win)])[-36:]


def groups(s):
    """Tournament places: players who did not burn by score, then burned players by the score before burning."""
    def ranked(qs, value):
        out = []
        for q in sorted(qs, key=lambda x: -value[x]):
            if out and value[out[-1][0]] == value[q]:
                out[-1].append(q)
            else:
                out.append([q])
        return out
    alive = [q for q in s['ps'] if s['state'][q] != 'burn']
    burned = [q for q in s['ps'] if s['state'][q] == 'burn']
    return ranked(alive, s['scores']) + ranked(burned, s['before'])


def view(s, p, v):
    """Fields the table screen needs on top of the usual club view."""
    if s['phase'] == 'lobby':
        v.update(bagSize=SIZE, bagRules=dict(gifts=GIFTS, stars=STARS, mittens=MITTENS, coal=COAL, turn=TURN,
                                             firstCoal=chance(tokens())))
        return
    bag = s['_bag']
    alive = [q for q in s['ps'] if s['state'][q] != 'burn']
    pot = s['stake'] * len(s['ps'])
    v.update(bag=counts(bag), coalChance=chance(bag), pot=pot,
             prize=pot if s.get('tour') else pot - min(pot - s['stake'], pot * 2 // 100),   # the bank after the 2% rake (bank.rake)
             leader=max((s['scores'][q] for q in alive), default=None),
             myRisk=0.0 if s['mitten'].get(p) else chance(bag))
    if s['phase'] == 'done':
        v['bagLeft'] = list(bag)        # the rest of the bag is shown after the match


def line(s, changes, names):
    """One-line group result: «Игорь вытянул 31 очко и забрал 9 800 ₽, двое сгорели на угле»."""
    win = s['winners']
    burned = sum(1 for q in s['ps'] if s['state'][q] == 'burn')
    who = ', '.join(names[q] for q in win)
    if all(s['state'][q] == 'burn' for q in s['ps']):
        pts = s['before'][win[0]]
        head = f'{who} рискнул(а) дольше всех: {pts} {plural(pts)} перед углём'
    else:
        pts = s['scores'][win[0]]
        head = f'{who} {"вытянул(а)" if len(win) == 1 else "вытянули по"} {pts} {plural(pts)}'
    if s.get('tour'):
        money = ''
    elif len(win) == 1:
        money = ' и забрал(а) ' + rub(changes[win[0]] + s['stake'])
    else:
        money = ' и поделили банк'
    tail = '' if not burned else ', все сгорели на угле' if burned == len(s['ps']) else f', {count(burned)} сгорел{"" if burned == 1 else "и"} на угле'
    return '🎅 Мешок' + (' · Турнир дня' if s.get('tour') else '') + ': ' + head + money + tail


def plural(n):
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        return 'очко'
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return 'очка'
    return 'очков'


def count(n):
    return {1: 'один', 2: 'двое', 3: 'трое', 4: 'четверо', 5: 'пятеро', 6: 'шестеро'}.get(n, str(n))


def rub(n):
    return f'{n:,}'.replace(',', ' ') + ' ₽'
