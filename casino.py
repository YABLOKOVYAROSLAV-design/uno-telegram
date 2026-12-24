"""Casino on wallet rubles (since 13.0). All outcomes are server-side; RTP is about 90%.

Jackpot (since 42): one pot per club. 2% of every stake goes into it out of the house edge: the player pays
nothing extra and the payout tables do not change (the casino edge used to vanish, now 2 of its ~10 points stay
in the pot). Every stake is a lottery ticket with a chance proportional to its size: 1 in "rubles staked per
hit" for each ruble. That volume is the largest of three: 350 000 before a week of data, last week's stakes after
that, and 50 times the pot. The last one keeps the jackpot fair: a stake's expected share of the pot is never more
than the 2% it puts in, so a big pot can't turn the casino into a positive bet (since the audit of 24.12.2026;
before it a whale could expect about 104 back per 100 staked once the pot was large).
The winner takes the whole pot to the wallet, the bot posts to the group, and the pot starts again from zero and
grows only from stakes. The club fund pays nothing into it, so no money appears from outside the stakes.
"""
from contextlib import closing
from math import comb
from secrets import randbelow
import secrets
import json
import time

import bank
from bank import day, need

ROUTES = ((75, 120), (50, 180), (30, 300))
LEGACY_ROUTES = ((80, 120), (60, 160), (40, 240))
STAKES = (100, 250, 500, 1000, 2500, 5000, 10000, 15000)
# Plinko: 12 rows of pegs, 13 pockets. Multipliers are tenths and mirror around the centre.
# Return to player is about 90% for every risk level (binomial pocket odds).
PLINKO_ROWS = 12
PLINKO = {risk: half + half[-2::-1] for risk, half in {
    'low': [100, 30, 18, 14, 10, 8, 5],
    'mid': [300, 100, 37, 10, 9, 7, 5],
    'high': [1600, 240, 83, 10, 6, 3, 2],
}.items()}
GAMES = ('flight', 'mine', 'slots', 'plinko', 'dice')
RETIRED = ('tower',)   # games that were removed: an open round is closed and paid out as it stands

JACKPOT_CUT = 2            # percent of every stake into the pot, out of the house edge
JACKPOT_VOLUME = 350_000   # rubles staked per expected hit until the pot is a week old (1 in 350 per 1 000)
JACKPOT_FLOOR = 100_000    # the adaptive volume never goes below this, so a quiet week cannot make it cheap
JACKPOT_DAYS = 7           # the adaptive volume is the sum of stakes over this many full Moscow days
JACKPOT_MAX = 50_000       # highest chance of one stake, per million (5%)
FAIR = 100 // JACKPOT_CUT  # rubles staked per hit are at least this many pots: a stake expects at most its cut back
MILLION = 1_000_000


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS arcade13(
        chat INTEGER, uid TEXT, stamp TEXT, balance INTEGER CHECK(balance>=0),
        rev INTEGER, body TEXT, PRIMARY KEY(chat,uid))""")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS jackpot(c INTEGER PRIMARY KEY,pot INTEGER NOT NULL CHECK(pot>=0),
        seed INTEGER NOT NULL,started INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS jackpot_day(c INTEGER,d TEXT,n INTEGER NOT NULL,PRIMARY KEY(c,d));
    CREATE TABLE IF NOT EXISTS jackpot_hit(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,name TEXT,n INTEGER,
        stake INTEGER,t INTEGER);
    """)


def money(n):
    return f'{n:,}'.replace(',', ' ') + ' ₽'


def jackpot(db, c, t):
    """The club's pot as (pot, seed, started). Starts it empty on first sight: it grows from stakes only."""
    row = db.execute('SELECT pot,seed,started FROM jackpot WHERE c=?', (c,)).fetchone()
    if row:
        return row
    db.execute('INSERT INTO jackpot VALUES(?,0,0,?)', (c, t))
    return 0, 0, t


def volume(db, c, t, started, pot=0):
    """Rubles staked per expected hit: the last full week of stakes once the pot is a week old,
    and never less than FAIR pots, so the pot a stake can win is worth at most what it put in."""
    if t - started < JACKPOT_DAYS * bank.DAY:
        vol = JACKPOT_VOLUME
    else:
        vol = max(JACKPOT_FLOOR, bank.first(db, 'SELECT coalesce(sum(n),0) FROM jackpot_day WHERE c=? AND d>=? AND d<?',
                                            c, day(t - JACKPOT_DAYS * bank.DAY), day(t)))
    return max(vol, pot * FAIR)


def chance(stake, vol):
    """Chance of one stake to hit, per million."""
    return min(JACKPOT_MAX, stake * MILLION // vol) if stake > 0 else 0


def lucky(stake, vol):
    """The draw of one stake. Its own secure generator, separate from the games' randbelow."""
    return secrets.randbelow(MILLION) < chance(stake, vol)


def ticket(db, c, u, name, stake, t):
    """One stake: 2% into the pot, one draw. Returns the pot won (0 when it did not fall)."""
    pot, _, started = jackpot(db, c, t)
    if stake <= 0:
        return 0
    pot += stake * JACKPOT_CUT // 100
    d = day(t)
    db.execute('INSERT INTO jackpot_day VALUES(?,?,?) ON CONFLICT(c,d) DO UPDATE SET n=n+excluded.n', (c, d, stake))
    db.execute("DELETE FROM jackpot_day WHERE c=? AND d<?", (c, day(t - 2 * JACKPOT_DAYS * bank.DAY)))
    if not lucky(stake, volume(db, c, t, started, pot)):
        db.execute('UPDATE jackpot SET pot=? WHERE c=?', (pot, c))
        return 0
    bank.log(db, c, u, t, 'casino', pot, pot, 'Казино · джекпот ' + money(pot))
    db.execute('INSERT INTO jackpot_hit(c,u,name,n,stake,t) VALUES(?,?,?,?,?,?)', (c, u, name, pot, stake, t))
    db.execute('UPDATE jackpot SET pot=0,seed=0 WHERE c=?', (c,))
    if not db.execute("SELECT 1 FROM club_quiet WHERE chat=? AND game='casino'", (c,)).fetchone():
        text = f'🎰 Джекпот казино сорван! {name} забирает {money(pot)} со ставки {money(stake)}.'
        text += '\nНовый джекпот копится со ставок.'
        db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'casino',key,? FROM rooms WHERE chat=?", (text, c))
    return pot


def jackpot_view(db, c, t):
    pot, _, started = jackpot(db, c, t)
    last = db.execute('SELECT name,n,t FROM jackpot_hit WHERE c=? ORDER BY id DESC LIMIT 1', (c,)).fetchone()
    return dict(pot=pot, cut=JACKPOT_CUT, per1000=volume(db, c, t, started, pot) // 1000,
                last=dict(name=last[0], n=last[1], t=last[2]) if last else None)


def step(state, action, arg, risk=None):
    game = state.get('round')
    if not game:
        need(action in GAMES and type(arg) is int and arg in STAKES)
        need(action != 'plinko' or risk in PLINKO, 'Выбери риск')
        need(arg <= state['balance'], 'Не хватает ₽ в кошельке')
        state['balance'] -= arg
        game = dict(rules=21, mode=action, stake=arg, path=[], pay=arg)
        state['round'] = game
        if action == 'dice':
            need(risk in ('eight','pair','high'), 'Выбери прогноз')
            x,y=randbelow(6)+1,randbelow(6)+1
            hit={'eight':x+y==8,'pair':x==y and x>1,'high':x+y>=9}[risk]
            game.update(path=[x,y],risk=risk,pay=arg*(324 if risk=='high' else 648)//100 if hit else 0)
        elif action == 'slots':
            reels = [randbelow(6) for _ in range(3)]
            game.update(path=reels, pay=arg*{1:174,2:10,3:0}[len(set(reels))]//10)
        elif action == 'plinko':
            # One fair coin per row: 0 bounces left, 1 bounces right. The pocket is the number of rights.
            path = [randbelow(2) for _ in range(PLINKO_ROWS)]
            game.update(path=path, risk=risk, pay=arg*PLINKO[risk][sum(path)]//10)
        else:
            return
    elif action == 'take':
        need(game['path'], 'Сначала сделай ход')
    elif game['mode']=='flight' and action=='route':
        need(type(arg) is int and 0<=arg<3)
        chance, factor = (ROUTES if game.get('rules')==21 else LEGACY_ROUTES)[arg]
        game['path'].append(arg)
        game['pay'] = game['pay']*factor//100 if randbelow(100)<chance else 0
        if game['pay'] and len(game['path'])<6:
            return
    elif game['mode']=='mine' and action=='dig':
        path=game['path']
        need(type(arg) is int and 0<=arg<16 and arg not in path)
        # Sampling without replacement, equivalent to placing traps up front.
        safe,rtp=(12,90) if game.get('rules')==21 else (13,96)
        trap=randbelow(16-len(path))<16-safe
        path.append(arg)
        k=len(path)
        game['pay']=0 if trap else game['stake']*rtp*comb(16,k)//(100*comb(safe,k))
        if not trap and k<safe:
            return
    else:
        raise ValueError('Открой текущий раунд')
    state['balance']+=game['pay']
    state['history']=[game]+state['history'][:9]
    state['round']=None


LABELS = {'dice':'Кости','tower':'Башня','flight': 'Полёт', 'mine': 'Кирка', 'slots': 'Слоты', 'plinko': 'Плинко'}


def transact(connect,auth,a):
    key,uid,name,_=auth(a['auth'])
    action=a.get('action','view')
    won=0
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()
        need(row,'Открой /casino в группе')
        chat=row[0]
        t=int(time.time())
        today=day(t)
        bank.ensure(db,chat,uid,name)
        bank.daily(db,chat,uid,t)
        bank.collect_user(db,chat,uid,t)   # Overdue debts are taken from the wallet before any new spending.
        row=db.execute('SELECT stamp,balance,rev,body FROM arcade13 WHERE chat=? AND uid=?',(chat,uid)).fetchone()
        stamp,_,rev,body=row or (today,0,0,'{"round":null,"history":[]}')
        s=json.loads(body)
        s['balance']=bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',chat,uid)
        g=s.get('round')
        if g and g['mode'] in RETIRED:
            # The game was removed mid-round: return what the round is worth now
            # (the stake before the first move, the current payout after it).
            s['balance']+=g['pay']
            s['history']=[g]+s['history'][:9]
            s['round']=None
            rev+=1
            if g['pay']:
                bank.log(db,chat,uid,t,'casino',g['pay'],g['pay'],'Казино · '+LABELS.get(g['mode'],'')+' · игра закрыта, возврат')
            db.execute('INSERT OR REPLACE INTO arcade13 VALUES(?,?,?,?,?,?)',(chat,uid,today,0,rev,json.dumps(s)))
            action='view'      # whatever the click was, it was meant for the closed round
        if action!='view':
            need(type(a.get('rev')) is int and a['rev']==rev,'Раунд изменился. Обнови стол')
            if not s['round'] or s['round'].get('rules')==21:
                need(a.get('rules')==21,'Условия изменились. Закрой и заново открой мини-приложение')
            before=s['balance']
            fresh=s['round'] is None and action in GAMES
            step(s,action,a.get('arg'),a.get('risk'))
            rev+=1
            delta=s['balance']-before
            if delta:
                g=s['round'] or s['history'][0]
                what='ставка' if s['round'] else 'итог '+format(delta,'+d')
                bank.log(db,chat,uid,t,'casino',abs(delta),delta,'Казино · '+LABELS.get(g['mode'],'')+' · '+what)
            import season
            if fresh:
                season.bet(db,chat,uid,t,a['arg'],'casino')   # Новогодний сезон: ❄ and tree toys for the stake
            if s['round'] is None and s['history']:
                import business
                business.casino_round(db,chat,uid,s['history'][0],t)
                season.casino_result(db,chat,uid,t,s['history'][0]['stake'],s['history'][0]['pay'])
            db.execute('INSERT OR REPLACE INTO arcade13 VALUES(?,?,?,?,?,?)',(chat,uid,today,0,rev,json.dumps(s)))
            if fresh:
                won=ticket(db,chat,uid,name,a['arg'],t)
        s['balance']=bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',chat,uid)
        return dict(s,rev=rev,plinko=PLINKO,stakes=STAKES,jackpot=dict(jackpot_view(db,chat,t),won=won))
