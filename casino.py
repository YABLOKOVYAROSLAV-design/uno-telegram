"""Casino on wallet rubles (since 13.0). All outcomes are server-side; RTP is about 90%."""
from contextlib import closing
from math import comb
from secrets import randbelow
import json
import time

import bank
from bank import day, need

ROUTES = ((75, 120), (50, 180), (30, 300))
LEGACY_ROUTES = ((80, 120), (60, 160), (40, 240))
STAKES = (100, 250, 500, 1000, 2500, 5000, 10000, 25000)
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


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS arcade13(
        chat INTEGER, uid TEXT, stamp TEXT, balance INTEGER CHECK(balance>=0),
        rev INTEGER, body TEXT, PRIMARY KEY(chat,uid))""")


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
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()
        need(row,'Открой /casino в группе')
        chat=row[0]
        t=int(time.time())
        today=day(t)
        bank.ensure(db,chat,uid,name)
        bank.daily(db,chat,uid,t)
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
            step(s,action,a.get('arg'),a.get('risk'))
            rev+=1
            delta=s['balance']-before
            if delta:
                g=s['round'] or s['history'][0]
                what='ставка' if s['round'] else 'итог '+format(delta,'+d')
                bank.log(db,chat,uid,t,'casino',abs(delta),delta,'Казино · '+LABELS.get(g['mode'],'')+' · '+what)
            if s['round'] is None and s['history']:
                import business
                business.casino_round(db,chat,uid,s['history'][0],t)
            db.execute('INSERT OR REPLACE INTO arcade13 VALUES(?,?,?,?,?,?)',(chat,uid,today,0,rev,json.dumps(s)))
        s['balance']=bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',chat,uid)
        return dict(s,rev=rev,plinko=PLINKO,stakes=STAKES)
