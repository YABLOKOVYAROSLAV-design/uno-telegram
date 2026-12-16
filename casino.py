"""Private, non-transferable arcade points. All outcomes are server-side."""
from contextlib import closing
from math import comb
from secrets import randbelow
import json
import time

from bank import day, need

ROUTES = ((80, 120), (60, 160), (40, 240))
STAKES = (50, 100, 250, 500)
# Plinko: 12 rows of pegs, 13 pockets. Multipliers are tenths and mirror around the centre.
# Return to player is about 96% for every risk level (binomial pocket odds).
PLINKO_ROWS = 12
PLINKO = {risk: half + half[-2::-1] for risk, half in {
    'low': [100, 30, 16, 13, 11, 10, 4],
    'mid': [300, 100, 40, 20, 10, 6, 3],
    'high': [1600, 240, 80, 20, 6, 2, 2],
}.items()}
GAMES = ('flight', 'mine', 'slots', 'plinko')


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS arcade13(
        chat INTEGER, uid TEXT, stamp TEXT, balance INTEGER CHECK(balance>=0),
        rev INTEGER, body TEXT, PRIMARY KEY(chat,uid))""")


def step(state, action, arg, risk=None):
    game = state.get('round')
    if not game:
        need(action in GAMES and type(arg) is int and arg in STAKES)
        need(action != 'plinko' or risk in PLINKO, 'Выбери риск')
        need(arg <= state['balance'], 'Недостаточно фишек')
        state['balance'] -= arg
        game = dict(mode=action, stake=arg, path=[], pay=arg)
        state['round'] = game
        if action == 'slots':
            reels = [randbelow(5) for _ in range(3)]
            game.update(path=reels, pay=arg*{1:12,2:1,3:0}[len(set(reels))])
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
        chance, factor = ROUTES[arg]
        game['path'].append(arg)
        game['pay'] = game['pay']*factor//100 if randbelow(100)<chance else 0
        if game['pay'] and len(game['path'])<6:
            return
    elif game['mode']=='mine' and action=='dig':
        path=game['path']
        need(type(arg) is int and 0<=arg<16 and arg not in path)
        # Sampling without replacement, equivalent to placing three traps up front.
        trap=randbelow(16-len(path))<3
        path.append(arg)
        k=len(path)
        game['pay']=0 if trap else game['stake']*96*comb(16,k)//(100*comb(13,k))
        if not trap and k<13:
            return
    else:
        raise ValueError('Открой текущий раунд')
    state['balance']+=game['pay']
    state['history']=[game]+state['history'][:9]
    state['round']=None


def transact(connect,auth,a):
    key,uid,_,_=auth(a['auth'])
    action=a.get('action','view')
    with closing(connect()) as db,db:
        # Looking at the table only reads; a play takes the write lock up front.
        db.execute('BEGIN' if action=='view' else 'BEGIN IMMEDIATE')
        row=db.execute('SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()
        need(row,'Открой /casino в группе')
        chat=row[0]
        today=day(time.time())
        row=db.execute('SELECT stamp,balance,rev,body FROM arcade13 WHERE chat=? AND uid=?',(chat,uid)).fetchone()
        stamp,balance,rev,body=row or (today,5000,0,'{"round":null,"history":[]}')
        s=json.loads(body)
        s['balance']=balance
        if stamp!=today:
            s['balance']=max(balance,5000-(s['round'] or {}).get('stake',0))
        if action!='view':
            need(type(a.get('rev')) is int and a['rev']==rev,'Раунд изменился. Обнови стол')
            step(s,action,a.get('arg'),a.get('risk'))
            rev+=1
        if row is None or stamp!=today or action!='view':
            db.execute('INSERT OR REPLACE INTO arcade13 VALUES(?,?,?,?,?,?)',
                       (chat,uid,today,s['balance'],rev,json.dumps(s)))
        return dict(s,rev=rev,plinko=PLINKO)
