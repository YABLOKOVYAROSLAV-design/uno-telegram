import bank
"""P28 club. Server-authoritative tables. No client-supplied scores or cards."""
from collections import Counter
from contextlib import closing
from functools import lru_cache
from itertools import combinations
import json
import zlib
import time
from game import require, today, TITLES, rng
import mafia
import bag
import season
import tourney

GAMES = {'durak':('Дурак',2,6),'poker':('Покер',2,9),'21':('21 очко',1,6),
         'nard':('Нарды',2,2),'city':('Кварталы',2,6),'mafia':('Мафия',4,10),'bag':(bag.NAME,3,6)}
# Tables with a buy-in. Since 13.0 every buy-in and payout goes through the wallet (b11_user.safe) in rubles.
MONEY = {'durak':'₽','poker':'₽','21':'₽','bag':'₽'}
RANKS='23456789TJQKA'
SUITS='♠♥♦♣'

def deck(short=False):
    a=[r+s for r in RANKS[4 if short else 0:] for s in SUITS]
    rng.shuffle(a)
    return a

def label(c):
    return c.replace('T','10')

def say(s,text):
    s['log']=(s['log']+[text])[-36:]

def after(ps,p,eligible):
    chain=ps[ps.index(p)+1:]+ps[:ps.index(p)+1]
    return next((q for q in chain if q in eligible),None)

def by(s,v=0):
    return dict.fromkeys(s['ps'],v)

def finish(s,winners,paid=None,loser=None):
    s.update(phase='done',winners=winners,turn=None,paid=paid or by(s),loser=loser)
    say(s,('Победа · '+', '.join(s['names'][q] for q in winners)) if winners else 'Партия завершена')

def split(paid,qs,value):
    for i,q in enumerate(qs):
        paid[q]+=value//len(qs)+(i<value%len(qs))

# Russian 21. J=2 Q=3 K=4 A=11. Two aces beat a regular 21.
def points(h):
    if len(h)==2 and all(c[0]=='A' for c in h):return 21
    return sum(int(c[0]) if c[0].isdigit() else dict(T=10,J=2,Q=3,K=4,A=11)[c[0]] for c in h)

def strength(h):
    v=points(h)
    if v>21:return -1
    return v+int(len(h)==2 and all(c[0]=='A' for c in h))

def score21(s,h):
    if not s.get('black10'):return points(h)
    total=sum(int(c[0]) if c[0].isdigit() else 11 if c[0]=='A' else 10 for c in h)
    for c in h:
        if c[0]=='A' and total>21:total-=10
    return total
def power21(s,h):
    n=score21(s,h)
    if not s.get('black10'):return strength(h)
    return -1 if n>21 else 22 if n==21 and len(h)==2 else n
def start21(s):
    d=deck(not s.get('black10'))
    s.update(_deck=d,_hands={q:[d.pop(),d.pop()] for q in s['ps']},_bank=[d.pop(),d.pop()],turn=s['ps'][0])
    advance21(s)

def advance21(s):
    ps=s['ps']
    while s['turn'] and (score21(s,s['_hands'][s['turn']])>=21 or not s['_deck']):
        if next_split11(s,s['turn']):continue
        i=ps.index(s['turn'])+1
        s['turn']=ps[i] if i<len(ps) else None
    if s['turn']:return
    bank=s['_bank']
    while score21(s,bank)<17 and s['_deck']:bank.append(s['_deck'].pop())
    b=power21(s,bank)
    pay=by(s)
    for q,h in s['_hands'].items():
        side=s.get('_split11',{}).get(q)
        stake=s['stake'] if side else s.get('_fees11',{}).get(q,s['stake'])
        for hand in ([side,h] if side else [h]):
            v=power21(s,hand)
            if side and v==22:v=21
            pay[q]+=stake*(0 if v<0 or v<b else 1 if v==b else 2)
            if s.get('black10') and v==22 and b<22:pay[q]+=stake//2
    say(s,'Банк · '+str(score21(s,bank)))
    finish(s,[q for q in ps if pay[q]>s.get('_fees11',{}).get(q,s['stake'])],pay)

def next_split11(s,p):
    second=s.get('_pending11',{}).pop(p,None)
    if second is None:return False
    s.setdefault('_split11',{})[p]=s['_hands'][p]
    s['_hands'][p]=second
    return True

def go21(s,p,op,a):
    h=s['_hands'][p]
    if op=='split':
        s.setdefault('_pending11',{})[p]=[h.pop(),s['_deck'].pop()]
        h.append(s['_deck'].pop())
        say(s,s['names'][p]+' · две руки')
    elif op=='hit':
        h.append(s['_deck'].pop())
        say(s,s['names'][p]+' берёт карту')
    else:
        if op=='double':
            h.append(s['_deck'].pop())
            say(s,s['names'][p]+' · удвоение')
        else:say(s,s['names'][p]+' · хватит')
        if next_split11(s,p):return advance21(s)
        i=s['ps'].index(p)+1
        s['turn']=s['ps'][i] if i<len(s['ps']) else None
    advance21(s)

# Toss-in and transfer. Attackers pass in seat order, defence is per pair.
def partners(s,p,q):
    return s.get('teams10') and s['ps'].index(p)%2==s['ps'].index(q)%2

def opponent(s,p):
    return after(s['ps'],p,[q for q in s['active'] if not partners(s,p,q)])
def durak_round(s,att,defender):
    s.update(att=att,defender=defender,turn=att,taking=False,pairs=[],passed=[],
             limit=min(6,len(s['_hands'][defender])),mode='attack')

def startdurak(s):
    size=s.get('pack10',36)
    require(size>=6*len(s['ps']),'Выберите колоду побольше')
    require(not s.get('teams10') or len(s['ps'])==4,'Для 2 на 2 нужны четверо')
    d=[x for x in deck() if x[0] in RANKS[-(size//4):]]
    h={q:[d.pop() for _ in range(6)] for q in s['ps']}
    bottom=d[0] if d else h[s['ps'][-1]][-1]
    suit=bottom[1]
    att=min(s['ps'],key=lambda q:min([RANKS.index(c[0]) for c in h[q] if c[1]==suit] or [99]))
    s.update(_deck=d,_hands=h,trump=bottom,active=s['ps'][:],out=[],discard=0)
    durak_round(s,att,after(s['ps'],att,s['ps']))

def beats(c,t,trump):
    return (c[1]==t[1] and RANKS.index(c[0])>RANKS.index(t[0])) or (c[1]==trump!=t[1])

def durak_ops(s,p):
    h=s['_hands'][p]
    if s['mode']=='defend':
        ops={'take':'Беру'}
        for i,(x,y) in enumerate(s['pairs']):
            if not y:
                for c in h:
                    if beats(c,x,s['trump'][1]):
                        ops[f'beat:{c}:{i}']='Бить '+label(x)
                    elif s.get('cheat'):
                        ops[f'bluff:{c}:{i}']='Схитрить · '+label(x)
        n=opponent(s,p)
        if s['variant']=='pass' and all(not y for x,y in s['pairs']) and len(s['pairs'])<min(6,len(s['_hands'][n])):
            for c in h:
                if c[0]==s['pairs'][0][0][0]:ops['send:'+c]='Перевести'
        return ops
    ops={'pass':'Пас' if s['taking'] else 'Бито'} if s['pairs'] else {}
    ranks={c[0] for pair in s['pairs'] for c in pair if c}
    if len(s['pairs'])<s['limit']:
        for c in h:
            if not ranks or c[0] in ranks:ops['atk:'+c]='Подкинуть' if ranks else 'Атаковать'
    return ops

def durak_end(s):
    ps=s['active'];f=s['defender'];h=s['_hands'];d=s['_deck']
    if not s['taking']:
        s['trumpSeen']=s.get('trumpSeen',0)+sum(bool(c and c[1]==s['trump'][1]) for pair in s['pairs'] for c in pair)
        count=sum(bool(y and not beats(y,x,s['trump'][1])) for x,y in s['pairs'])
        if count:s.setdefault('_fair9',{}).setdefault(f,[0,0])[0]+=count
    flat=[c for pair in s['pairs'] for c in pair if c]
    if s['taking']:
        h[f].extend(flat);say(s,s['names'][f]+' забирает · '+str(len(flat)))
    else:
        s['discard']+=len(flat);say(s,'Бито · '+str(len(flat)))
    j=ps.index(s['att'])
    order=[q for q in ps[j:]+ps[:j] if q!=f]+[f]
    for q in order:
        while d and len(h[q])<6:h[q].append(d.pop())
    s['previous']=dict(pairs=s['pairs'],att=s['att'],defender=f,taking=s['taking'])
    s['pairs']=[]
    s['out'].extend(q for q in order if not h[q])
    s['active']=[q for q in ps if h[q]]
    active=s['active']
    if active and s.get('teams10') and all(partners(s,active[0],q) for q in active):
        winners=[q for q in s['ps'] if not partners(s,q,active[0])]
        pay=by(s);split(pay,winners,len(s['ps'])*s['stake'])
        return finish(s,winners,pay)
    if len(active)<=1:
        if not active:finish(s,[],by(s,s['stake']));return
        pay=by(s);split(pay,s['out'],len(s['ps'])*s['stake'])
        say(s,'Дурак · '+s['names'][active[0]])
        finish(s,s['out'],pay,active[0]);return
    q=after(ps,f,active) if s['taking'] or f not in active else f
    durak_round(s,q,opponent(s,q))

def durak_throw(s):
    ps=s['active'];i=ps.index(s['att'])
    s['mode']='attack'
    for q in ps[i:]+ps[:i]:
        if q==s['defender'] or partners(s,q,s['defender']) or q in s['passed']:continue
        # Each attacking seat explicitly accepts the table, even with no legal toss.
        if not s['taking'] or len(durak_ops(s,q))>1:
            s['turn']=q;return
    durak_end(s)

def godurak(s,p,op,a):
    h=s['_hands'][p];parts=op.split(':');name=s['names'][p]
    if op=='challenge':
        bad=next(((x,y) for x,y in s['pairs'] if y and not beats(y,x,s['trump'][1])),None)
        require(bad,'Все карты побиты по правилам')
        s.setdefault('_fair9',{}).setdefault(p,[0,0])[1]+=1
        say(s,name+' замечает подмену · '+label(bad[0])+' → '+label(bad[1]))
        s['taking']=True
        return durak_end(s)
    if op=='take':
        s['taking']=True;say(s,name+' берёт · можно подкинуть')
    elif op=='pass':
        s['passed'].append(p);say(s,name+(' · пас' if s['taking'] else ' · бито'))
    else:
        c=parts[1];h.remove(c);say(s,name+' · '+label(c));s['passed']=[]
        if parts[0] in ('beat','bluff'):
            ix=int(parts[2])
            s['pairs'][ix][1]=c
            s['log'][-1]=name+' · '+label(s['pairs'][ix][0])+' → '+label(c)
        else:
            s['pairs'].append([c,None])
            if parts[0]=='send':
                n=opponent(s,p)
                s.update(defender=n,att=p,limit=min(6,len(s['_hands'][n])))
                say(s,'Перевод → '+s['names'][n])
    if not s['taking'] and any(not y for x,y in s['pairs']):
        s.update(mode='defend',turn=s['defender'])
    else:durak_throw(s)

# No-limit hold'em. A hand is a separate buy-in, with a rotating button.
POKER=['Старшая карта','Пара','Две пары','Тройка','Стрит','Флеш','Фулл-хаус','Каре','Стрит-флеш']
def rank5(hand):
    vals=sorted((RANKS.index(c[0])+2 for c in hand),reverse=True)
    flush=len({c[1] for c in hand})==1
    straight=5 if vals==[14,5,4,3,2] else vals[0] if len(set(vals))==5 and vals[0]-vals[4]==4 else 0
    if straight and flush:return (8,straight)
    counts=sorted(((n,r) for r,n in Counter(vals).items()),reverse=True)
    ns=tuple(n for n,v in counts)
    if flush:return (5,*vals)
    if straight:return (4,straight)
    return ({(4,1):7,(3,2):6,(3,1,1):3,(2,2,1):2,(2,1,1,1):1}.get(ns,0),*(v for n,v in counts))

def best(h):return max(rank5(t) for t in combinations(h,5))

def combination(cards):
    rank=best(cards)
    five=max(combinations(cards,5),key=rank5)
    order={r:i for i,r in enumerate(rank[1:])}
    ordered=sorted(five,key=lambda c:(order.get(RANKS.index(c[0])+2,99),-(RANKS.index(c[0])+2)))
    if rank[0] in (4,8) and rank[1]==5:ordered=sorted(five,key=lambda c:(c[0]=='A',-RANKS.index(c[0])))
    names=[RANKS[r-2].replace('T','10') for r in rank[1:]]
    return dict(cards=list(ordered),title=('Роял-флеш' if rank==(8,14) else POKER[rank[0]]),
                detail=' · '.join(names),key=list(rank))

def compare_high(a,b):
    if a[0]!=b[0]:return POKER[a[0]]+' сильнее комбинации «'+POKER[b[0]]+'».'
    if a==b:return 'Пятёрки равны. Масть преимущества не даёт.'
    i=next(i for i in range(1,len(a)) if a[i]!=b[i])
    cause='Решил кикер' if a[0] in (1,2,3,7) and i>(2 if a[0]==2 else 1) else 'Старше по рангу'
    return cause+' · '+RANKS[a[i]-2].replace('T','10')+' против '+RANKS[b[i]-2].replace('T','10')

def recap(s):
    if len(poker_live(s))==1:return 'Все остальные сбросили карты. Вскрытия нет.'
    if len(s['winners'])>1:return 'Равные пятёрки делят банк. Масть преимущества не даёт.'
    seq=sorted([tuple(v['key']) for v in s['five'].values()],reverse=True)
    return compare_high(*seq[:2])

def compare_each(s,q):
    if q in s['fold']:return 'Карты сброшены до вскрытия.'
    if q not in s.get('five',{}):return 'Остальные игроки сбросили карты.'
    for pot in s['pots']:
        if q in pot['pool'] and q not in pot['winners']:
            other=pot['winners'][0]
            return s['names'][other]+' · '+compare_high(s['five'][other]['key'],s['five'][q]['key'])
    return ''

def put(s,q,n):
    n=min(n,s['stack'][q]);s['stack'][q]-=n;s['round'][q]+=n;s['bets'][q]+=n

def startpoker(s):
    d=deck();ps=s['ps'];btn=ps[s['button']%len(ps)]
    sb=btn if len(ps)==2 else after(ps,btn,ps)
    bb=after(ps,sb,ps)
    unit=s['stake']//50
    s.update(_deck=d,_hands={q:[d.pop(),d.pop()] for q in ps},board=[],stack=by(s,s['stake']),
        bets=by(s),round=by(s),fold=[],dealer=btn,unit=unit,step=unit,price=unit,acted={},turn=after(ps,bb,ps))
    put(s,sb,unit//2);put(s,bb,unit)
    say(s,f'Блайнды {unit//2} / {unit}')

def poker_live(s):
    return [q for q in s['ps'] if q not in s['fold']]

def poker_end(s):
    live=poker_live(s);ps=s['ps'];paid=s['stack'].copy();base=0
    ranks={q:best(s['_hands'][q]+s['board']) for q in live} if len(live)>1 else {live[0]:(0,)}
    if len(live)>1:
        s['show']={q:s['_hands'][q] for q in live}
        s['combos']={q:POKER[v[0]] for q,v in ranks.items()}
        s['five']={q:combination(s['_hands'][q]+s['board']) for q in live}
    s.update(pots=[],refund=by(s))
    w=[]
    i=ps.index(s['dealer'])+1
    for level in sorted(set(s['bets'].values())-{0}):
        eligible=[q for q in ps[i:]+ps[:i] if s['bets'][q]>=level]
        pot=len(eligible)*(level-base);base=level
        pool=[q for q in eligible if q in live]
        if len(eligible)==1 or not pool:
            split(paid,eligible,pot);split(s['refund'],eligible,pot);continue
        top=max(ranks[q] for q in pool)
        wins=[q for q in pool if ranks[q]==top]
        split(paid,wins,pot);w.extend(wins)
        if s['pots'] and s['pots'][-1]['pool']==pool:s['pots'][-1]['amount']+=pot
        else:s['pots'].append(dict(pool=pool,amount=pot,winners=wins))
    for pot in s['pots']:
        say(s,'Банк '+str(pot['amount'])+' · '+', '.join(s['names'][q] for q in pot['winners']))
    assert sum(paid.values())==len(ps)*s['stake']
    finish(s,list(dict.fromkeys(w)),paid)
    s['why']=recap(s) if len(s['pots'])<=1 else 'Каждый банк разыгран между участниками, покрывшими эту ставку.'
    s['outcomes']={q:poker_outcome(s,q) for q in ps}
    s['reasons']={q:compare_each(s,q) for q in ps}

def poker_outcome(s,q):
    if q in s['fold']:return 'Пас'
    if q not in s['winners']:return 'Проигрыш'
    if len(poker_live(s))==1:return 'Победа без вскрытия'
    if len(s['winners'])==1:return 'Победа'
    if len(s.get('pots',[]))>1:return 'Доля банка'
    return 'Делёж банка'

def poker_ops(s,p):
    due=s['price']-s['round'][p];stack=s['stack'][p]
    ops={'call':'Чек' if not due else 'Колл '+str(min(due,stack)),'fold':'Пас'}
    if stack>due and (p not in s['acted'] or s['price']-s['acted'][p]>=s['step']) and any(s['stack'][q] for q in poker_live(s) if q!=p):
        ops['raise']='Повысить до';ops['all']='Олл-ин'
    return ops

def gopoker(s,p,op,a):
    ps=s['ps'];name=s['names'][p];title=poker_ops(s,p)[op]
    if op=='fold':s['fold'].append(p)
    elif op=='call':put(s,p,s['price']-s['round'][p])
    else:
        cap=s['stack'][p]+s['round'][p]
        n=cap if op=='all' else a.get('n')
        require(type(n)==int and s['price']<n<=cap and (n==cap or n>=s['price']+s['step']),'Проверь сумму повышения')
        put(s,p,n-s['round'][p]);s['step']=max(s['step'],n-s['price']);s['price']=n
        title+=' '+str(n)
    say(s,name+' · '+title)
    s['acted'][p]=s['price']
    live=poker_live(s)
    if len(live)==1:return poker_end(s)
    while True:
        playing=[q for q in live if s['stack'][q]]
        waiting=[q for q in playing if s['round'][q]<s['price'] or (len(playing)>1 and q not in s['acted'])]
        if waiting:s['turn']=after(ps,p,waiting);return
        if len(s['board'])==5:return poker_end(s)
        d=s['_deck'];d.pop()
        s['board'].extend(d.pop() for _ in range(1 if s['board'] else 3))
        say(s,{3:'Флоп',4:'Тёрн',5:'Ривер'}[len(s['board'])])
        s.update(round=by(s),price=0,step=s['unit'],acted={});p=s['dealer']

# Short backgammon. 24 = bar, -1 = off. Each side has its own coordinates.
def startnard(s):
    row=[0]*25
    for i,n in [(23,2),(12,5),(7,3),(5,5)]:row[i]=n
    if s.get('long10'):
        row=[0]*25;row[23]=15
        s.update(steps10=by(s),head10=0)
    a=b=0
    while a==b:a,b=rng.randint(1,6),rng.randint(1,6)
    s.update(rows={p:row[:] for p in s['ps']},turn=s['ps'][a<b],dice=[a,b],rolled=[a,b],_undo=[])
    if s.get('long10'):
        s.update(dice=[],rolled=[])
    say(s,f'Первый бросок · {a} : {b}')

def single(row,opp,d):
    for i in ([24] if row[24] else range(24)):
        if not row[i]:continue
        j=i-d
        if j<0:
            if any(row[6:]) or (j< -1 and any(row[i+1:])):continue
            j=-1
        if j>=0 and opp[23-j]>1:continue
        b=list(row);c=list(opp);b[i]-=1
        if j>=0:
            b[j]+=1
            if c[23-j]:c[23-j]=0;c[24]+=1
        yield i,j,tuple(b),tuple(c)

@lru_cache(maxsize=5000)
def routes(b,c,dice):
    moves=[];mx=0
    for d in set(dice):
        rest=list(dice);rest.remove(d)
        for i,j,x,y in single(b,c,d):
            n=1+routes(x,y,tuple(rest))[0]
            if n>mx:moves=[];mx=n
            if n==mx:moves.append((i,j,d))
    if mx==1:
        high=max(m[2] for m in moves)
        moves=[m for m in moves if m[2]==high]
    return mx,tuple(moves)

# Club long game. Same direction, opposite starting points. No hits.
def choices10(s,p,q):
    b,c,d=tuple(s['rows'][p]),tuple(s['rows'][q]),tuple(s['dice'])
    if not s.get('long10'):return routes(b,c,d)[1]
    cap=2 if not s['steps10'][p] and len(s['rolled'])==2 and s['rolled'][0]==s['rolled'][1] and s['rolled'][0] in (3,4,6) else 1
    return long_routes(b,c,d,cap-s['head10'])[1]

@lru_cache(maxsize=6000)
def long_routes(b,c,dice,head):
    mx=0;moves=[]
    for d in set(dice):
        rest=list(dice);rest.remove(d)
        for i in range(24):
            if not b[i] or (i==23 and not head):continue
            j=i-d
            if j<0:
                if any(b[6:]) or (j<-1 and any(b[i+1:])):continue
                j=-1
            if j>=0 and c[(j+12)%24]:continue
            nxt=list(b);nxt[i]-=1
            if j>=0:
                nxt[j]+=1
                # A continuous barrier must leave at least one opponent ahead.
                oppview=nxt[12:24]+nxt[:12]
                if sum(c)==15 and any(all(oppview[a:a+6]) and not any(c[:a]) for a in range(19)):continue
            size=1+long_routes(tuple(nxt),c,tuple(rest),head-(i==23))[0]
            if size>mx:moves=[];mx=size
            if size==mx:moves.append((i,j,d))
    if mx==1:
        largest=max(m[2] for m in moves);moves=[m for m in moves if m[2]==largest]
    return mx,tuple(moves)


def nard_ops(s,p):
    if not s['dice'] and not s['rolled']:return {'roll':'Бросить кости'}
    q=after(s['ps'],p,s['ps'])
    moves=choices10(s,p,q)
    ops={f'mv:{i}:{j}:{d}':f'{i+1} → {j+1}' for i,j,d in moves}
    if not moves:ops['end']='Закончить ход' if not s['dice'] else 'Нет ходов · передать'
    if s['_undo']:ops['undo']='Отменить'
    return ops

def gonard(s,p,op,a):
    q=after(s['ps'],p,s['ps'])
    if op=='roll':
        x,y=rng.randint(1,6),rng.randint(1,6)
        s.update(dice=[x,y]*(1+(x==y)),rolled=[x,y]);say(s,s['names'][p]+f' · {x} : {y}')
    elif op=='end':
        if s.get('long10'):s['steps10'][p]+=1;s['head10']=0
        s.update(dice=[],rolled=[],turn=q,_undo=[])
    elif op=='undo':
        v=s['_undo'].pop()
        s['rows'],s['dice']=v[:2]
        if len(v)>2:s['head10']=v[2]
    else:
        i,j,d=map(int,op.split(':')[1:])
        if s.get('long10'):
            s['_undo'].append([s['rows'],s['dice'][:],s['head10']])
            b=s['rows'][p][:];c=s['rows'][q];b[i]-=1
            if j>=0:b[j]+=1
            if i==23:s['head10']+=1
        else:
            b,c=next((x,y) for f,t,x,y in single(s['rows'][p],s['rows'][q],d) if (f,t)==(i,j))
            s['_undo'].append([s['rows'],s['dice'][:]])
        s['rows']={p:list(b),q:list(c)};s['dice'].remove(d)
        if not any(b):
            s['value']=1 if sum(c)<15 else 3 if not s.get('long10') and any(c[18:]) else 2
            say(s,['','Победа','Марс','Кокс'][s['value']]);finish(s,[p],loser=q)

# Original real estate game, 32 sites in a riverside city.
# group, purchase cost, rent without development, unit construction
LOTS=[
('Причал',-1,0,0,0),('Ткацкая',0,80,5,50),('Афиша',-2,0,0,0),('Керамика',0,100,7,50),
('Такси',8,180,25,0),('Липовая',1,120,8,50),('Сбор',-3,0,0,0),('Акации',1,140,10,50),
('Изолятор',-4,0,0,0),('Джаз',2,160,12,100),('Вода',9,150,0,0),('Театр',2,180,14,100),
('Экспресс',8,180,25,0),('Биржа',3,200,16,100),('Газета',-5,0,0,0),('Пассаж',3,220,18,100),
('Бульвар',-6,0,0,0),('Гранит',4,240,20,150),('Афиша',-2,0,0,0),('Мрамор',4,260,22,150),
('Трамвай',8,180,25,0),('Клевер',5,280,24,150),('Свет',9,150,0,0),('Оранжерея',5,300,26,150),
('Арест',-7,0,0,0),('Маяк',6,320,28,200),('Газета',-5,0,0,0),('Марина',6,340,31,200),
('Паром',8,180,25,0),('Галактика',7,370,36,200),('Налог',-8,0,0,0),('Вершина',7,420,48,200)]
DISTRICTS={g:[i for i,t in enumerate(LOTS) if t[1]==g] for g in range(10)}
NEWS=[
 [('Фестиваль на пирсе', 'move',0),('Ночная премия','cash',100),('Ремонт фасадов','repair',25),
  ('Ревизия','jail',0),('Пропуск','free',0),('Открытие театра','move',11),
  ('Платный проезд','cash',-50),('К открытию башни','move',31),('Премия архитектора','cash',150)],
 [('Дивиденды','cash',80),('Штраф за парковку','cash',-30),('Перенос офиса','move',13),
  ('Страховой случай','cash',-100),('Вызов в суд','jail',0),('Амнистия','free',0),
  ('Ярмарка','move',0),('Продажа коллекции','cash',200),('Налог на постройки','repair',40)]]

# Stable IDs for existing rooms. Cost, group, rent and building limits stay in LOTS.
def city(name,rule,desc,rows,transport,headlines):
    names=[x[0] for x in LOTS]
    assert len(rows.split('|'))==16
    for i,title in zip([i for i,t in enumerate(LOTS) if 0<=t[1]<8],rows.split('|')):names[i]=title
    for i,title in zip([4,12,20,28],transport.split('|')):names[i]=title
    names[0]='Старт'
    return dict(name=name,rule=rule,desc=desc,names=names,headlines=headlines.split('|'))

CITIES={
 'iva':city('Иваново','Ситцевая ярмарка','Первый владелец обеих фабрик получает 40 из банка.',
 'Меланжевый двор|Ситцевый двор|Парк Степанова|Дом-корабль|Прядильная фабрика|Ткацкая фабрика|Площадь Пушкина|Набережная Уводи|Улица Куконковых|Лежневская|Площадь Революции|Проспект Ленина|Площадь Победы|Садовая|Шереметевский проспект|Текстильный край',
 'Вокзал|Троллейбус|Экспресс|Автостанция','День города на Уводи|Ночная смена|Экскурсия по фабрике|Ситцевый базар'),
 'msk':city('Москва','Час пик','Первые два визита гостей на твой транспорт приносят по 20 из банка.',
 'Измайлово|Сокольники|Лефортово|Таганка|Замоскворечье|Павелецкая|Арбат|Пресня|ВДНХ|Парк Горького|Чистые пруды|Патриаршие пруды|Тверская|Остоженка|Москва-Сити|Зарядье',
 'Метро|Аэроэкспресс|Кольцевая|Речной вокзал','Огни столицы|Ночной экспресс|Прогулка по Замоскворечью|Праздник на Арбате'),
 'vvo':city('Владивосток','Рейс через бухту','После остановки на пароме один раз за партию можно пройти ещё 1–3 клетки.',
 'Луговая|Чуркин|Маяк|Морской вокзал|Корабельная|Спортивная гавань|Светланская|Золотой Рог|Миллионка|Фокина|Орлиное Гнездо|Нагорный парк|Океанский проспект|Русский мост|Остров Русский|Золотой мост',
 'Фуникулёр|Экспресс|Порт|Паром','День флота|Ночная разгрузка|Регата в гавани|Рыбный рынок'),
 'evn':city('Ереван','Вернисаж','При первой сделке за партию оба участника получают по 20 из банка.',
 'Аван|Норк|Арабкир|Конд|Вернисаж|Каскад|Улица Абовяна|Северный проспект|Парк Победы|Матенадаран|Проспект Маштоца|Сарыан|Опера|Площадь Свободы|Кентрон|Площадь Республики',
 'Метро|Вокзал|Экспресс|Канатная дорога','Ночь музеев|Премия мастера|Открытие Каскада|Ярмарка на Вернисаже'),
 'lca':city('Лимассол','Высокий сезон','За первые две аренды побережья на клетках 13 и 15 банк доплачивает владельцу по 20.',
 'Западный пляж|Оливковая роща|Старый город|Старый порт|Площадь замка|Яхтенный причал|Набережная Молос|Марина|Муниципальный сад|Винный двор|Линия прибоя|Песчаная бухта|Дасуди|Пальмовая аллея|Морской квартал|Средиземная башня',
 'Автовокзал|Круизный порт|Катер|Паром','Парусная регата|Вечер на яхте|Гости на причале|Праздник вина')}
ATLAS10={'iva': (['Музей ивановского ситца', 'Щудровская палатка', 'Дом-подкова', 'Дом-корабль', 'Большая Ивановская мануфактура', 'Меланжевый комбинат', 'Площадь Пушкина', 'Набережная Уводи', 'Лежневская улица', 'Садовая улица', 'Площадь Революции', 'Проспект Ленина', 'Парк Степанова', 'Парк Харинка', 'Шереметевский проспект', 'Площадь Победы'], ['Музей|ситца', 'Щудровская|палатка', 'Дом-|подкова', 'Дом-|корабль', 'БИМ', 'Меланж.|комбинат', 'Пл.|Пушкина', 'Наб.|Уводи', 'Лежневская', 'Садовая', 'Пл.|Революции', 'Пр-т|Ленина', 'Парк|Степанова', 'Парк|Харинка', 'Шереметев-|ский пр-т', 'Пл.|Победы'], ['Вокзал', 'Троллей-|бус', 'Экспресс', 'Авто-|вокзал']), 'msk': (['Измайлово', 'Сокольники', 'Лефортово', 'Таганка', 'Замоскворечье', 'Павелецкая', 'Арбат', 'Остоженка', 'ВДНХ', 'Парк Горького', 'Чистые пруды', 'Патриаршие пруды', 'Тверская', 'Зарядье', 'Москва-Сити', 'Пресня'], ['Измай-|лово', 'Соколь-|ники', 'Лефор-|тово', 'Таганка', 'Замоскво-|речье', 'Павелец-|кая', 'Арбат', 'Остоженка', 'ВДНХ', 'Парк|Горького', 'Чистые|пруды', 'Патриарш.|пруды', 'Тверская', 'Зарядье', 'Москва-|Сити', 'Пресня'], ['Метро', 'Аэро-|экспресс', 'Кольцевая', 'Речной|вокзал']), 'vvo': (['Луговая', 'Чуркин', 'Маяк', 'Морской вокзал', 'Корабельная', 'Спортивная гавань', 'Светланская', 'Золотой Рог', 'Миллионка', 'Улица Фокина', 'Орлиное Гнездо', 'Нагорный парк', 'Океанский проспект', 'Остров Русский', 'Русский мост', 'Золотой мост'], ['Луговая', 'Чуркин', 'Маяк', 'Морской|вокзал', 'Корабель-|ная', 'Спортив.|гавань', 'Светлан-|ская', 'Золотой|Рог', 'Миллионка', 'Ул.|Фокина', 'Орлиное|Гнездо', 'Нагорный|парк', 'Океанск.|пр-т', 'Остров|Русский', 'Русский|мост', 'Золотой|мост'], ['Фуникулёр', 'Экспресс', 'Порт', 'Паром']), 'evn': (['Аван', 'Норк', 'Арабкир', 'Конд', 'Вернисаж', 'Каскад', 'Улица Абовяна', 'Северный проспект', 'Парк Победы', 'Матенадаран', 'Проспект Маштоца', 'Улица Сарьяна', 'Опера', 'Площадь Свободы', 'Кентрон', 'Площадь Республики'], ['Аван', 'Норк', 'Арабкир', 'Конд', 'Вернисаж', 'Каскад', 'Ул.|Абовяна', 'Северный|пр-т', 'Парк|Победы', 'Матена-|даран', 'Пр-т|Маштоца', 'Ул.|Сарьяна', 'Опера', 'Пл.|Свободы', 'Кентрон', 'Пл.|Республики'], ['Метро', 'Вокзал', 'Экспресс', 'Канатная|дорога']), 'lca': (['Замок', 'Старый город', 'Старый порт', 'Площадь замка', 'Анексартисиас', 'Площадь Сариполу', 'Набережная Молос', 'Марина', 'Муниципальный сад', 'Зоопарк', 'Дасуди', 'Акти Олимпион', 'Аматус', 'Курион', 'Гермасойя', 'Агиос Тихонас'], ['Замок', 'Старый|город', 'Старый|порт', 'Площадь|замка', 'Анексар-|тисиас', 'Пл.|Сариполу', 'Наб.|Молос', 'Марина', 'Муниц.|сад', 'Зоопарк', 'Дасуди', 'Акти|Олимпион', 'Аматус', 'Курион', 'Гермасойя', 'Агиос|Тихонас'], ['Авто-|вокзал', 'Круизный|порт', 'Катер', 'Паром'])}
for mid,(titles,labels,transports) in ATLAS10.items():
    c=CITIES[mid]
    c['labels']=c['names'][:]
    for i,title,short in zip([i for i,l in enumerate(LOTS) if 0<=l[1]<8],titles,labels):
        c['names'][i]=title
        c['labels'][i]=short
    for i,short in zip([4,12,20,28],transports):
        c['labels'][i]=short
        c['names'][i]=short.replace('-|','').replace('|',' ')
    c['labels'][16]=c['names'][16]='Сквер'
CITIES['iva']['headlines']=['День города','Текстильная выставка','Фестиваль на Уводи','День проспекта']
CITIES['lca']['desc']='Первые две аренды Молос и Марины приносят владельцу по 20 из банка.'
LEGACY=dict(name='Кварталы',rule='',desc='',names=[x[0] for x in LOTS],headlines=[])
def chosen(s):
    if s['phase']!='lobby':return s.get('mapid','old')
    votes=s.get('ballot',{})
    counts=Counter(votes[q] for q in s['ps'] if q in votes)
    if not counts:return s.get('fallback','iva')
    choices=[i for i in CITIES if counts[i]==max(counts.values())]
    return votes[s['ps'][0]] if votes.get(s['ps'][0]) in choices else choices[0]

def mapdata(s):
    return s.get('edition') or CITIES.get(chosen(s),LEGACY)
def lotname(s,i):return mapdata(s)['names'][i]
def bonus(s,p,n):
    s['cash'][p]+=n
    say(s,mapdata(s)['rule']+' · '+s['names'][p]+' +'+str(n))
def check_festival(s):
    if s.get('local') and s.get('mapid')=='iva' and not s.get('festival'):
        q=s['owners'][9]
        if q and q==s['owners'][11]:s['festival']=True;bonus(s,q,40)
def city_rental(s,i,owner):
    if not s.get('local'):return
    if s['mapid']=='msk' and i in (4,12,20,28):
        visits=s.setdefault('visits',{})
        if visits.get(owner,0)<2:visits[owner]=visits.get(owner,0)+1;bonus(s,owner,20)
    if s['mapid']=='lca' and i in (13,15) and s.get('season',0)<2:
        s['season']=s.get('season',0)+1;bonus(s,owner,20)


def startcity(s):
    mid=s.pop('lockedMap','iva')
    s.update(mapid=mid,mapVersion=2,edition=CITIES[mid],trades=by(s),income=by(s),ferry=[])
    say(s,'Кварталы · '+CITIES[mid]['name'])

    packs=[list(range(len(x))) for x in NEWS]
    for pack in packs:rng.shuffle(pack)
    s.update(pos=by(s),cash=by(s,1500),jail=by(s,-1),free={q:[] for q in s['ps']},_packs=packs,
      owners=[None]*32,build=[0]*32,pledge=[False]*32,out=[],turn=s['ps'][0],double=0,mode='roll',
      dice=[],extra=False,focus=0,auction=None,offer=None,debt=None,queue=[],votes=[])

def alive(s):return [q for q in s['ps'] if q not in s['out']]
def portfolio(s,p):return [i for i,x in enumerate(s['owners']) if x==p]
def cityturn(s):
    if not s['extra']:
        s['turn']=after(s['ps'],s['turn'],alive(s));s['double']=0
    s.update(mode='roll',extra=False,focus=s['pos'][s['turn']])

def charge(s,p,amount,to=None):
    if s['cash'][p]<amount:
        s.update(mode='debt',debt=dict(to=to,n=amount));return
    s['cash'][p]-=amount
    if to:s['cash'][to]+=amount
    say(s,s['names'][p]+' платит '+str(amount)+' → '+(s['names'][to] if to else 'банк'))

def lockup(s,p):
    s['jail'][p]=0;s['pos'][p]=8;s.update(extra=False,mode='end',focus=8)
    say(s,s['names'][p]+' в изоляторе')

def rent(s,i):
    _,g,c,r,b=LOTS[i];q=s['owners'][i];level=s['build'][i]
    if not q or s['pledge'][i] or s.get('closed10')==i:return 0
    n=sum(s['owners'][x]==q for x in DISTRICTS[g])
    if g==8:return 25*2**(n-1)
    if g==9:return (10 if n==2 else 4)*sum(s['dice'])
    if level:return r*[1,5,13,28,36,45][level]
    return r*(2 if n==len(DISTRICTS[g]) else 1)

def move(s,p,index):
    if index>=32:s['cash'][p]+=150;say(s,'За круг · +150')
    i=index%32;s['pos'][p]=i;s.update(mode='end',focus=i)
    if s.get('closed10')==i:
        s.pop('closed10');say(s,'Ремонт · без аренды');return
    name,g,*_=LOTS[i];name=lotname(s,i);say(s,s['names'][p]+' → '+name)
    if g>=0:
        q=s['owners'][i]
        if not q:s['mode']='buy'
        elif q!=p and rent(s,i):
            charge(s,p,rent(s,i),q)
            if s.get('debt'):s['debt']['rent']=i
            else:
                s.setdefault('income',by(s))[q]+=rent(s,i)
                city_rental(s,i,q)
    elif g==-7:lockup(s,p)
    elif g in (-3,-8):charge(s,p,200 if g==-3 else 100)
    elif g in (-2,-5):
        d=int(g==-5);pack=s['_packs'][d];k=pack.pop(0)
        title,e,v=NEWS[d][k]
        idx={(0,0):0,(0,1):1,(0,5):2,(1,6):3}.get((d,k))
        if s.get('local') and s.get('mapVersion')==2:
            if (d,k)==(0,2):
                pack.append(k)
                s['closed10']=next((j for j in (29,31,23,21,15,13,9,11,7,5,3,1,17,19,25,27) if s['owners'][j]),29)
                say(s,'Ремонт · '+lotname(s,s['closed10'])+' · следующий визит без аренды')
                return
            if idx is not None:
                for j in [(21,23),(9,11),(13,15),(29,31)][idx]:
                    if s['owners'][j] and not s['pledge'][j]:bonus(s,s['owners'][j],25)
        if idx is not None and mapdata(s)['headlines']:title=mapdata(s)['headlines'][idx]
        if (d,k)==(0,7):title='Открытие · '+lotname(s,31)
        if (d,k)==(1,2):title='Переезд · '+lotname(s,13)
        say(s,title+(' · '+str(v) if e=='cash' else ''))
        if e=='free':s['free'][p].append([d,k]);return
        pack.append(k)
        if e=='move':move(s,p,v+(32 if v<i else 0))
        elif e=='jail':lockup(s,p)
        elif e=='repair':charge(s,p,sum(v*x for j,x in enumerate(s['build']) if s['owners'][j]==p))
        elif v<0:charge(s,p,-v)
        else:s['cash'][p]+=v

def rollcity(s,p):
    x,y=rng.randint(1,6),rng.randint(1,6);s.update(dice=[x,y],extra=False)
    say(s,s['names'][p]+f' · {x} : {y}')
    if s['jail'][p]>=0:
        if x!=y:
            s['jail'][p]+=1
            if s['jail'][p]<3:s['mode']='end';return
            charge(s,p,50)
            if s['debt']:s['debt']['release']=True;return
        s['jail'][p]=-1
    elif x==y:
        s['double']+=1
        if s['double']==3:lockup(s,p);return
        s['extra']=True
    move(s,p,s['pos'][p]+x+y)

def start_auction(s,i,first):
    s.update(mode='auction',focus=i,auction=dict(active=alive(s),high=None,bid=0,p=first))
    say(s,'Аукцион · '+lotname(s,i))

def lot_ops(s,p):
    ops={}
    for i in portfolio(s,p):
        name,g,c,r,b=LOTS[i];group=DISTRICTS[g];amt=s['cash'][p]
        levels=[s['build'][x] for x in group];l=s['build'][i]
        if not max(levels):
            if s['pledge'][i]:
                if s['mode']!='debt' and amt>=(c*55+99)//100:ops['lift:'+str(i)]='Выкупить · '+str((c*55+99)//100)
            else:ops['mort:'+str(i)]='Заложить · +'+str(c//2)
        if not b:continue
        houses=sum(v for v in s['build'] if v<5)
        if l and l==max(levels) and (l<5 or houses<=28):ops['sell:'+str(i)]='Продать этаж · +'+str(b//2)
        if s['mode']!='debt' and l==min(levels) and l<5 and amt>=b and (houses<32 if l<4 else s['build'].count(5)<12) and all(s['owners'][x]==p and not s['pledge'][x] for x in group):
            ops['build:'+str(i)]=('Отель' if l==4 else 'Дом')+' · '+str(b)
    return ops

def city_ops(s,p):
    m=s['mode']
    if m=='auction':
        return {'bid':'Ставка','pass':'Выйти'} if s['cash'][p]>s['auction']['bid'] else {'pass':'Выйти'}
    if m=='trade':return {'accept':'Принять','reject':'Отклонить'} if p==s['offer']['to'] else {'reject':'Отозвать'}
    ops=lot_ops(s,p);amt=s['cash'][p]
    if m=='roll':
        ops['roll']='Бросить кубики'
        if s['jail'][p]>=0:
            if amt>=50:ops['bail']='Выйти · 50'
            if s['free'][p]:ops['free']='Пропуск'
    if m=='buy':
        price=LOTS[s['focus']][2]
        if amt>=price:ops['buy']='Купить · '+str(price)
        ops['auction']='На торги'
    if m=='end':
        ops['end']='Ещё бросок' if s['extra'] else 'Завершить ход'
        if s.get('local') and s.get('mapid')=='vvo' and s['pos'][p]==28 and p not in s['ferry']:
            for n in (1,2,3):ops['ferry:'+str(n)]='Паром +'+str(n)
    if m=='debt':
        if amt>=s['debt']['n']:ops['pay']='Оплатить долг'
        elif not any(x.startswith(('mort:','sell:')) for x in ops):ops['broke']='Банкротство'
    if len(alive(s))>1:ops['trade']='Обмен'
    return ops

def exchange(s,p,a):
    q=a.get('q');v=a.get('n',0);give=a.get('give');get=a.get('get')
    require(q!=p and q in alive(s) and type(v)==int and -s['cash'][q]<=v<=s['cash'][p],'Проверь сумму и участника')
    require(give is not None or get is not None,'Добавь участок')
    for who,i in [(p,give),(q,get)]:
        if i is None:continue
        require(type(i)==int and i in portfolio(s,who) and not s['pledge'][i] and not any(s['build'][x] for x in DISTRICTS[LOTS[i][1]]),'Нужен свободный от залога и построек участок')
    s.update(offer=dict(to=q,n=v,give=give,get=get,prev=s['mode']),mode='trade')

def gocity(s,p,op,a):
    m=s['mode'];i=s['focus'];cash=s['cash'];owners=s['owners'];ps=s['ps']
    if op.startswith('ferry:'):
        s['ferry'].append(p);say(s,'Рейс через бухту');move(s,p,28+int(op[-1]));return
    if op=='trade':exchange(s,p,a);return
    if m=='trade':
        t=s['offer'];q=t['to'];owner=s['turn']
        if op=='accept':
            cash[owner]-=t['n'];cash[q]+=t['n']
            if t['give'] is not None:owners[t['give']]=q
            if t['get'] is not None:owners[t['get']]=owner
            for partner in (q,owner):s.setdefault('trades',by(s))[partner]+=1
            if s.get('local') and s.get('mapid')=='evn' and not s.get('fair'):
                s['fair']=True;bonus(s,q,20);bonus(s,owner,20)
        say(s,'Обмен состоялся' if op=='accept' else 'Обмен отменён')
        s.update(offer=None,mode=t['prev']);return
    if m=='auction':
        b=s['auction']
        if op=='bid':
            n=a.get('n');require(type(n)==int and b['bid']<n<=cash[p],'Нужна более высокая ставка в пределах бюджета')
            b.update(high=p,bid=n);say(s,s['names'][p]+' · '+str(n))
        else:b['active'].remove(p)
        b['p']=after(ps,p,[q for q in b['active'] if q!=b['high']])
        if b['p']:return
        if b['high']:
            owners[i]=b['high'];cash[b['high']]-=b['bid'];say(s,'Купил · '+s['names'][b['high']])
        s.update(auction=None,mode='end')
        if s['queue']:start_auction(s,s['queue'].pop(0),s['turn'])
        elif s.pop('postbank',False):s.update(mode='roll',focus=s['pos'][s['turn']])
        return
    if ':' in op:
        k,v=op.split(':');j=int(v);name,g,c,r,b=LOTS[j];name=lotname(s,j)
        cash[p]+={'lift':-((c*55+99)//100),'mort':c//2,'build':-b,'sell':b//2}[k]
        if k in ('mort','lift'):s['pledge'][j]=k=='mort'
        else:s['build'][j]+=1 if k=='build' else -1
        say(s,s['names'][p]+' · '+name+' · '+{'lift':'выкуп','mort':'залог','build':'застройка','sell':'продажа'}[k]);return
    if op=='roll':rollcity(s,p)
    elif op=='end':cityturn(s)
    elif op=='buy':
        cash[p]-=LOTS[i][2];owners[i]=p;s['mode']='end';say(s,s['names'][p]+' покупает «'+lotname(s,i)+'»')
    elif op=='auction':start_auction(s,i,after(ps,p,alive(s)))
    elif op in ('free','bail'):
        if op=='free':
            d,k=s['free'][p].pop();s['_packs'][d].append(k)
        else:cash[p]-=50
        s['jail'][p]=-1
    elif op=='pay':
        debt=s['debt'];s.update(debt=None,mode='end');charge(s,p,debt['n'],debt['to'])
        if 'rent' in debt:
            s.setdefault('income',by(s))[debt['to']]+=debt['n']
            city_rental(s,debt['rent'],debt['to'])
        if debt.get('release'):
            s['jail'][p]=-1;move(s,p,s['pos'][p]+sum(s['dice']))
    elif op=='broke':
        q=s['debt']['to'];s['out'].append(p);s['votes']=[];say(s,s['names'][p]+' · банкротство')
        for j in portfolio(s,p):
            cash[p]+=s['build'][j]*LOTS[j][4]//2
            s['build'][j]=0;owners[j]=q
            if not q:s['pledge'][j]=False;s['queue'].append(j)
        if q:cash[q]+=cash[p];s['free'][q].extend(s['free'][p])
        else:
            for d,k in s['free'][p]:s['_packs'][d].append(k)
        s['free'][p]=[];cash[p]=0;s.update(debt=None,extra=False)
        if len(alive(s))==1:finish(s,alive(s),loser=s['out'][0]);return
        cityturn(s)
        if s['queue']:
            s['postbank']=True;start_auction(s,s['queue'].pop(0),s['turn'])

START={'21':start21,'poker':startpoker,'durak':startdurak,'nard':startnard,'city':startcity,'mafia':mafia.start,'bag':bag.start}
GO={'21':go21,'poker':gopoker,'durak':godurak,'nard':gonard,'city':gocity,'mafia':mafia.go,'bag':bag.go}

def table(k,rev=0,button=0):
    s=dict(k=k,rev=rev,button=button,phase='lobby',ps=[],names={},log=[],ready=[],abort=[],
                stake={'21':100,'durak':100,'poker':1000,'bag':1000}.get(k,0),variant='throw',cheat=False,turn=None)
    if k in tourney.CHIPS and tourney.open_now():set_tour(s,True)
    return s

def set_tour(s,on):
    """Турнир дня: the table plays on tournament chips, the wallet is never touched."""
    k=s['k']
    if on and not s.get('tour'):s.update(tour=True,moneyStake=s['stake'],stake=tourney.CHIPS[k])
    elif not on and s.get('tour'):s.update(tour=False,stake=s.pop('moneyStake',s['stake']))
    else:s['tour']=bool(on)

def paid_table(s):
    """True when the table's buy-ins and payouts move wallet rubles."""
    return s['k'] in MONEY and not s.get('tour')

def actor(s):
    if s.get('auction'):return s['auction']['p']
    if s.get('offer'):return s['offer']['to']
    return s['turn']

def legal(s,p):
    k=s['k'];ps=s['ps'];host=ps and p==ps[0];ops={}
    if s['phase']=='done':
        return {'rematch':'Реванш тем же составом','again':'Новый сбор'} if p in ps else {'again':'Открыть лобби'}
    if s['phase']=='lobby':
        if ps and time.time()-s.get('touched',time.time())>=1800:
            ops['clear']='Собрать заново'
        if p not in ps:
            if len(ps)<GAMES[k][2]:ops['join']='Занять место'
            return ops
        if host:
            if paid_table(s):ops['stake']='Взнос'
            if k in tourney.CHIPS and (s.get('tour') or tourney.open_now()):
                ops['tour']='Играть на кошелёк' if s.get('tour') else 'Турнир дня'
            if k=='durak':ops.update(variant='Переводной',cheat='Шулерство')
            ops['config10']='Формат'
            if k=='city':ops['local']='Правило города'
            for q in ps[1:]:ops['kick:'+q]='Убрать'
            if len(ps)>=(max(GAMES[k][1],tourney.MIN_PLAYERS) if s.get('tour') else GAMES[k][1]) and set(ps)==set(s['ready']):ops['start']='Начать партию'
        if k=='city':ops.update(map='Голос за город',piece='Фигурка')
        ops['ready']='Отменить готовность' if p in s['ready'] else 'Я готов'
        ops['leave']='Выйти'
        return ops
    if k=='mafia' and p=='@timer':return {'tick':'Время вышло'} if mafia.due(s,time.time()) else {}
    if p not in ps:return {}
    if k=='mafia':ops=mafia.ops(s,p)
    if p==actor(s):
        if k=='21':
            ops={'hit':'Ещё карту','stand':'Хватит'}
            h=s['_hands'][p]
            if s.get('black10') and len(h)==2 and p not in s.get('_fees11',{}):
                ops['double']='Удвоить'
                if h[0][0]==h[1][0] and len(s['_deck'])>=2:ops['split']='Разделить'
        else:ops={'poker':poker_ops,'durak':durak_ops,'nard':nard_ops,'city':city_ops,'bag':bag.ops}[k](s,p)
    elif s.get('offer') and p==s['turn']:ops={'reject':'Отозвать'}
    if k=='durak' and s.get('cheat') and p in s['active'] and p!=s['defender'] and not partners(s,p,s['defender']) and not s['taking'] and any(y for x,y in s['pairs']):
        ops['challenge']='Проверить'
    if k=='city' and p in alive(s) and s['mode'] in ('roll','end'):
        ops['vote']='Отозвать голос за подсчёт' if p in s['votes'] else 'Закончить по капиталу'
    if time.time()-s.get('touched',time.time())>=86400:
        ops['expire']='Вернуть взносы и закрыть стол' if paid_table(s) else 'Закрыть зависшую партию'
    ops['cancel']='Отозвать голос' if p in s['abort'] else 'Отменить партию'
    return ops

def schema(db):
    tourney.schema(db)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS club_archive(chat INTEGER,game TEXT,rev INTEGER,match INTEGER,day TEXT,body TEXT,PRIMARY KEY(chat,game,rev));
    CREATE TABLE IF NOT EXISTS club_replay(chat INTEGER,game TEXT,match INTEGER,rev INTEGER,data BLOB,PRIMARY KEY(chat,game,match,rev));
    CREATE TABLE IF NOT EXISTS club_awards(chat INTEGER,uid TEXT,award TEXT,day TEXT,PRIMARY KEY(chat,uid,award));
    CREATE TABLE IF NOT EXISTS club_photos(chat INTEGER,uid TEXT,photo TEXT,PRIMARY KEY(chat,uid));
    CREATE TABLE IF NOT EXISTS club_skins(chat INTEGER,uid TEXT,game TEXT,item TEXT,PRIMARY KEY(chat,uid,game,item));
    CREATE TABLE IF NOT EXISTS club_invites(chat INTEGER,sender TEXT,target TEXT,ts INTEGER,PRIMARY KEY(chat,sender));
    CREATE TABLE IF NOT EXISTS club_postcards(id INTEGER PRIMARY KEY,chat INTEGER,rev INTEGER,retry REAL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS club_tables(chat INTEGER,game TEXT,body TEXT NOT NULL,PRIMARY KEY(chat,game));
    CREATE TABLE IF NOT EXISTS club_players(chat INTEGER,game TEXT,uid TEXT,name TEXT,balance INTEGER CHECK(balance>=0),
        games INTEGER DEFAULT 0,wins INTEGER DEFAULT 0,day TEXT DEFAULT '',losses INTEGER DEFAULT 0,
        bonus TEXT DEFAULT '',PRIMARY KEY(chat,game,uid));
    CREATE TABLE IF NOT EXISTS club_quiet(chat INTEGER,game TEXT,PRIMARY KEY(chat,game));
    CREATE TABLE IF NOT EXISTS club_messages(id INTEGER PRIMARY KEY,chat INTEGER,game TEXT,room TEXT,text TEXT,retry REAL DEFAULT 0);
    """)

def is_admin(p):
    import admin  # admin imports club, so import it lazily
    return p in admin.admins()

# Games whose results the bot posts to the group. A row in club_quiet turns them off.
NOTIFY=('uno',*GAMES,'sport','markets','business','season')
def quiet(db,chat,k):
    return db.execute('SELECT 1 FROM club_quiet WHERE chat=? AND game=?',(chat,k)).fetchone() is not None
def muted(db,chat):
    return [k for k, in db.execute('SELECT game FROM club_quiet WHERE chat=?',(chat,)) if k in NOTIFY]

def account(db,chat,k,p,name):
    db.execute("""INSERT INTO club_players(chat,game,uid,name,balance) VALUES(?,?,?,?,?)
      ON CONFLICT(chat,game,uid) DO UPDATE SET name=excluded.name""",(chat,k,p,name,0))

def wallet(db,chat,k,p):
    """(rubles in the player's wallet, ''). The same wallet pays every table."""
    return (bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',chat,p),'')

def transfer(db,chat,k,p,n,label=None):
    """Move n rubles between the wallet and a table: minus is a buy-in, plus a payout or refund."""
    if not n:return
    name=bank.first(db,'SELECT name FROM club_players WHERE chat=? AND game=? AND uid=?',chat,k,p) or bank.first(db,'SELECT n FROM b11_user WHERE c=? AND u=?',chat,p) or 'Игрок'
    bank.ensure(db,chat,p,name)
    title=label or GAMES[k][0]+(' · взнос' if n<0 else ' · выплата')
    try:bank.log(db,chat,p,int(time.time()),'table',abs(n),n,title)
    except ValueError:require(False,'Недостаточно ₽ в кошельке у одного из участников')

def nameplate(n):return TITLES[min(len(TITLES)-1,n)]

def standings(db,chat,k):
    return [dict(id=q,name=n,games=g,wins=w,title=nameplate(l if day==today() else 0)) for q,n,g,w,day,l in db.execute(
        'SELECT uid,name,games,wins,day,losses FROM club_players WHERE chat=? AND game=? ORDER BY wins DESC,games,name',(chat,k))]

def rake_table(db,chat,s):
    if s['k'] in MONEY:
        # Club commission: RAKE% of what each winner takes from the table, into the club fund.
        fees=s.get('_fees11',{})
        s['rake11']={q:bank.rake(s['paid'][q],fees.get(q,s['stake'])) for q in s['ps']}
        now=int(time.time())
        for q,n in s['rake11'].items():
            if n:
                s['paid'][q]-=n
                bank.to_fund(db,chat,q,now,'rake',n,GAMES[s['k']][0]+' · комиссия стола '+str(bank.RAKE)+'%')

def settle_club(db,chat,key,s):
    changes={q:s['paid'][q]-s.get('_fees11',{}).get(q,s['stake']) for q in s['ps']} if s['k'] in MONEY else None
    tour=s.get('tour')
    # A tournament match is free: no wallet payouts and no regular game awards, only tournament points.
    if not tour:bank.finish(db,chat,s['names'],s['ps'],s['winners'],s['k'],s['rev']+1,changes)
    k=s['k'];lines=['P28  /  '+GAMES[k][0]+(' · Турнир дня' if tour else ' · итоги')]
    for q in s['ps']:
        lost=int(s['loser']==q)
        db.execute("""UPDATE club_players SET games=games+1,wins=wins+?,losses=(CASE WHEN day=? THEN losses ELSE 0 END)+?,day=?
         WHERE chat=? AND game=? AND uid=?""",(int(q in s['winners']),today(),lost,today(),chat,k,q))
        cut=s.get('rake11',{}).get(q,0)
        if not tour:transfer(db,chat,k,q,s['paid'][q],GAMES[k][0]+' · итог '+format(changes[q],'+d')+' ₽'+(' · комиссия '+str(cut)+' ₽' if cut else '') if k in MONEY else None)
        lines.append(('★ ' if q in s['winners'] else '')+s['names'][q]+(f"  {changes[q]:+} ₽" if k in MONEY and not tour else ''))
    if k=='poker':
        lines=['P28  /  Покер · '+('Турнир дня · ' if tour else '')+('Делёж' if len(s['winners'])>1 else 'Победа')+' · '+', '.join(s['names'][q] for q in s['winners']),s['why']]
        if s.get('hands10'):
            lines.extend(f"Раздача {i} · "+', '.join(s['names'][q] for q in a['winners']) for i,a in enumerate(s['hands10'],1))
        if not s.get('hands10') and len(s.get('pots',()))>1:
            for i,pot in enumerate(s['pots']):
                lines.append(('Основной' if not i else 'Побочный '+str(i))+' банк · '+str(pot['amount'])+' → '+', '.join(s['names'][q] for q in pot['winners']))
        if not s.get('hands10') and s['board']:lines.append('Стол · '+' '.join(map(label,s['board'])))
        for q in sorted(s['ps'],key=lambda x:-s['paid'][x]):
            result=None if s.get('hands10') else s.get('five',{}).get(q)
            lines.append(s['names'][q]+' · '+s['outcomes'][q]+f" · {s['paid'][q]-s['stake']:+}"+(' фишек' if tour else ' ₽')+(' · '+result['title']+'  '+' '.join(map(label,result['cards'])) if result else ''))
    if k=='city':
        lines[0]+=' · '+mapdata(s)['name']
        lines.append('Звания сегодня')
        lines.extend(x['name']+' · '+x['title'] for x in standings(db,chat,k) if x['id'] in s['ps'])
    if k=='mafia':
        lines=['P28  /  Мафия · '+('мафия захватила город' if s['side']=='maf' else 'город победил'),*[x for x in s['log'] if x.startswith(('Утро','День'))]]
        lines.append('Роли')
        lines.extend(('★ ' if q in s['winners'] else '')+s['names'][q]+' · '+mafia.ROLES[s['_roles'][q]] for q in s['ps'])
    if k=='bag':lines=[bag.line(s,changes or by(s),s['names'])]
    if k=='21':lines.append('Банк · '+str(score21(s,s['_bank'])))
    if k=='durak' and s['loser']:lines.append('Дурак · '+s['names'][s['loser']])
    if tour:
        got=s.get('tourPts')
        lines.append('Очки турнира · '+', '.join(s['names'][q]+' '+str(n) for q,n in sorted(got.items(),key=lambda x:-x[1])) if got else 'Турнир дня · '+tourney.why_not(s['ps']))
    if not quiet(db,chat,k):
        db.execute('INSERT INTO club_messages(chat,game,room,text) VALUES(?,?,?,?)',(chat,k,key,'\n'.join(lines)[:3800]))
    if k=='bag':
        # Новогодний сезон: the winner may find a toy (15%) and «выиграй Мешок со ставкой от 2 500 ₽» counts
        season.won(db,chat,k,s['rev']+1,s['winners'],0 if tour else s['stake'],int(time.time()))

def transition(db,chat,key,s,p,name,a,photo=""):
    k=s['k'];op=a['op'];ps=s['ps'];money=paid_table(s)
    cost=s['stake']*s.get('series10',1)
    require(op in legal(s,p),'Действие недоступно. Проверьте очередь.')
    if op=='clear':
        return table(k,s['rev'],s['button'])
    if op=='expire':
        if money:
            for q in ps:transfer(db,chat,k,q,s.get('_fees11',{}).get(q,cost))
        return table(k,s['rev'],s['button'])
    if op=='rematch':
        nxt=table(k,s['rev'],s['button']+1)
        nxt.update(ps=ps,names=s['names'],photos=s.get('photos',{}),variant=s['variant'])
        stake=s.get('moneyStake') if s.get('tour') else s.get('stakeHand10',s['stake'])
        if nxt.get('tour'):nxt['moneyStake']=stake
        else:nxt['stake']=stake
        for field in ('cheat','local','pieces','pack10','teams10','long10','target10','black10','series10','timer10'):
            if field in s:nxt[field]=s[field]
        if k=='city':nxt['fallback']=s.get('mapid','iva')
        say(nxt,'Реванш · подтвердите участие')
        return nxt
    if op=='again':
        return table(k,s['rev'],s['button']+1)
    if op=='join':
        # The first player to sit down sets the table: Турнир дня in the evening, the wallet otherwise.
        if not ps and k in tourney.CHIPS:set_tour(s,tourney.open_now())
        account(db,chat,k,p,name);ps.append(p);s.setdefault('photos',{})[p]=photo;s['names'][p]=name;say(s,name+' за столом')
    elif op=='leave' or op.startswith('kick:'):
        q=p if op=='leave' else op.split(':')[1];ps.remove(q);s.get('ballot',{}).pop(q,None);s.get('photos',{}).pop(q,None);s['ready']=[];say(s,s['names'].pop(q)+' покидает стол')
    elif op=='config10':
        field=a.get('field');v=a.get('n')
        options={'durak':{'pack10':[24,36,52],'teams10':[0,1]},'21':{'black10':[0,1]},'nard':{'long10':[0,1],'target10':[1,3,5,7]},'poker':{'series10':[1,3,5,7]},'city':{},'mafia':{},'bag':{}}
        if k!='bag':options[k]['timer10']=mafia.DAY_TIMERS if k=='mafia' else TIMERS   # the bag always runs a 20 s turn
        require(type(v)==int and type(field)==str and v in options[k].get(field,[]),'Проверь формат')
        require(not (field=='timer10' and v==0 and paid_table(s)),'На столе со взносом таймер хода нужен всегда')
        s[field]=v;s['ready']=[]
    elif op=='stake':
        require(a.get('n') in stakes(k) and type(a.get('n'))==int,'Неверный взнос')
        s.update(stake=a['n'],ready=[])
    elif op=='cheat':
        s.update(cheat=not s.get('cheat'),ready=[])
    elif op=='tour':
        require(s.get('tour') or tourney.open_now(),'Турнир дня идёт с 20:00 до 23:00')
        set_tour(s,not s.get('tour'));s['ready']=[]
        say(s,'Турнир дня · играем на фишки' if s['tour'] else 'Игра на кошелёк')
    elif op=='piece':
        require(a.get('id') in ('car','sail','star','crown','gem','jet'),'Выбери фишку')
        s.setdefault('pieces',{})[p]=a['id']
    elif op=='map':
        mid=a.get('id');require(isinstance(mid,str) and mid in CITIES,'Выбери город')
        before=chosen(s);s.setdefault('ballot',{})[p]=mid
        if before!=chosen(s):s['ready']=[]
        elif p in s['ready']:s['ready'].remove(p)
    elif op=='local':
        s.update(local=not s.get('local'),ready=[])
    elif op=='variant':
        s.update(variant='throw' if s['variant']=='pass' else 'pass',ready=[])
    elif op=='ready':
        if p in s['ready']:s['ready'].remove(p)
        else:
            if money:bank.collect_user(db,chat,p,int(time.time()))   # Overdue debts are taken from the wallet before any new spending.
            require(not money or wallet(db,chat,k,p)[0]>=cost,'Не хватает ₽ в кошельке. Уменьшите взнос.')
            s['ready'].append(p)
    elif op=='start':
        if s.get('tour'):
            require(tourney.open_now(),'Турнир дня закрыт. Выключите турнирный режим, чтобы играть на кошелёк')
            require(len(ps)>=tourney.MIN_PLAYERS,f'В Турнире дня нужно минимум {tourney.MIN_PLAYERS} игрока. Или выключите турнир и играйте на кошелёк')
            s['tourDay']=tourney.day()
        for q in ps:
            if money:
                bank.collect_user(db,chat,q,int(time.time()))
                require(wallet(db,chat,k,q)[0]>=cost,s['names'].get(q,'Игрок')+' · не хватает ₽ в кошельке')
            if money:transfer(db,chat,k,q,-cost)
        say(s,'Турнир дня · партия на фишки' if s.get('tour') else 'Партия началась')
        if k=='city':s['lockedMap']=chosen(s)
        s['phase']='game';START[k](s)
    elif op=='vote':
        if p in s['votes']:s['votes'].remove(p)
        else:s['votes'].append(p)
        if set(s['votes'])==set(alive(s)):
            worth={q:s['cash'][q]+sum(LOTS[i][2]//(2 if s['pledge'][i] else 1)+LOTS[i][4]*s['build'][i] for i in portfolio(s,q)) for q in alive(s)}
            s['worth']=worth
            last=[q for q in worth if worth[q]==min(worth.values())]
            finish(s,[q for q in worth if worth[q]==max(worth.values())],loser=s['out'][0] if s['out'] else last[0] if len(last)==1 else None)
    elif op=='cancel':
        if p in s['abort']:s['abort'].remove(p)
        else:s['abort'].append(p)
        if set(ps)==set(s['abort']):
            if money:
                for q in ps:transfer(db,chat,k,q,s.get('_fees11',{}).get(q,cost))
            return table(k,s['rev'],s['button'])
    else:
        if k=='city' and s['votes']:
            s['votes']=[]
            say(s,'Поле изменилось. Для итогов нужно новое голосование')
        if k=='21' and op in ('double','split'):
            if money:transfer(db,chat,k,p,-cost)
            s.setdefault('_fees11',{})[p]=2*cost
        GO[k](s,p,op,a)
    if k=='city' and s['phase'] in ('game','done'):check_festival(s)
    if s['phase']=='done' and k=='poker' and s.get('series10',1)>1:
        series=s.setdefault('scores10',by(s))
        for q in ps:series[q]+=s['paid'][q]
        hands=s.setdefault('hands10',[])
        hands.append(dict(stake=s['stake'],why=s['why'],paid=s['paid'],winners=s['winners'],board=s['board'],five=s.get('five',{})))
        if len(hands)<s['series10']:
            for field in ('paid','winners','loser','show','combos','five','outcomes','refund','pots','why','reasons'):s.pop(field,None)
            s.update(phase='game',button=s['button']+1)
            startpoker(s);return s
        s['stakeHand10']=s['stake'];s['stake']=cost
        s.update(paid=series,winners=[q for q in ps if series[q]==max(series.values())],why='Итоги турнира по сумме фишек',outcomes={q:'Турнир · '+str(series[q]) for q in ps})
    if s['phase']=='done' and k=='nard':
        score=s.setdefault('scores10',by(s));score[p]+=s['value']
        s.setdefault('rounds10',[]).append([p,s['value']])
        if score[p]<s.get('target10',1):
            s.update(phase='game');startnard(s);return s
    if s['phase']=='done':
        if money:rake_table(db,chat,s)
        if s.get('tour'):
            got=tourney.record(db,chat,k,s['rev']+1,ps,tourney.club_groups(s),s['names'])
            s['tourPts']=got
            if got is None:say(s,'Турнир дня · '+tourney.why_not(ps))
        remember(db,chat,s)
        settle_club(db,chat,key,s)
    return s

def stakes(k):return [500,1000,2000,5000,10000,25000,50000,100000] if k=='poker' else bag.STAKES if k=='bag' else [100,250,500,1000,2500,5000,10000,25000,50000]

def view(db,chat,s,p):
    k=s['k'];done=s['phase']=='done'
    v={key:val for key,val in s.items() if not key.startswith('_')}
    v.update(equip=bank.persona(db,chat,p),me=p,actor=actor(s),ops=legal(s,p),day=today(),online=[q for q in s['ps'] if time.time()-presence9.get((chat,k,q),0)<43])
    v.pop('clock10',None);v['timer10']=limit10(s)
    if s['phase']=='game' and limit10(s) and s.get('clock10') and s['clock10']['p']==actor(s):v['left10']=max(0,round(s['clock10']['at']+limit10(s)-time.time(),1))
    if k=='mafia':
        v.pop('left10',None)
        if s['phase']=='game' and s.get('until'):v['left10']=max(0,round(s['until']-time.time(),1))
        v['span10']=mafia.NIGHT if s.get('stage')=='night' else limit10(s)
        if '_roles' in s:mafia.view(s,p,v)
    if done and k=='durak':v['fair9']=s.get('_fair9',{})
    if k=='bag':bag.view(s,p,v)
    if k=='city':v['curve9']=s.get('_curve9',[])
    if k in tourney.CHIPS:v.update(tour=bool(s.get('tour')),tourOpen=tourney.open_now(),tourCloses=tourney.closes())
    if k in MONEY:
        n,last=wallet(db,chat,k,p)
        v.update(balance=n,unitName=MONEY[k],stakes=stakes(k),skins=[it for it, in db.execute('SELECT item FROM club_skins WHERE chat=? AND uid=? AND game=?',(chat,p,k))])
    if k=='city':
        v['custom11']={q:bank.persona(db,chat,q).get('piece') for q in s['ps']}
        v.update(selectedMap=chosen(s),edition=mapdata(s))
        if s['phase']=='lobby':v['atlas']={key:{l:r[l] for l in ('name','rule','desc')} for key,r in CITIES.items()}
        else:
            v['rents']=[rent(s,i) for i in range(32)]
            v['capital']={q:s['cash'][q]+sum(LOTS[i][2]//(2 if s['pledge'][i] else 1)+LOTS[i][4]*s['build'][i] for i in portfolio(s,q)) for q in s['ps']}
    if k=='city' or s['phase']!='game':v['ranking']=standings(db,chat,k)
    if k=='poker' and not done:
        recent=db.execute("SELECT MAX(rev) FROM club_archive WHERE chat=? AND game='poker'",(chat,)).fetchone()[0]
        if recent:v['lastPoker']=recent
    if k=='poker' and s['phase']=='game' and p in s['_hands'] and p not in s['fold'] and len(s['board'])>=3:
        v['myCombo']=combination(s['_hands'][p]+s['board'])
    if k=='poker' and done and 'outcomes' not in s:
        v['outcomes']={q:poker_outcome(s,q) for q in s['ps']}
        v['five']={q:combination(h+s['board']) for q,h in s.get('show',{}).items() if len(h+s['board'])>=5}
    if '_hands' in s:
        v['hand']=s['_hands'].get(p,[]);v['counts']={q:len(h) for q,h in s['_hands'].items()}
        v['left']=len(s['_deck'])
        if k=='21':
            v['bank']=s['_bank'] if done else s['_bank'][:1]
            v['points']=score21(s,v['hand'])
            v['fees11']=s.get('_fees11',{})
            if n<s['stake'] and not s.get('tour'):
                v['ops'].pop('double',None);v['ops'].pop('split',None)
            if done:
                v['splits11']=s.get('_split11',{})
                v['sideTotals11']={q:score21(s,h) for q,h in v['splits11'].items()}
            elif p in s.get('_split11',{}):v['other11']=s['_split11'][p];v['second11']=True
            elif p in s.get('_pending11',{}):v['other11']=s['_pending11'][p]
            if done:v.update(show=s['_hands'],totals={q:score21(s,h) for q,h in s['_hands'].items()},bankValue=score21(s,s['_bank']))
    return v

presence9={}
def transact(connect,auth,a):
    key,p,name,photo=auth(a['auth']);k=a['k'];op=a.get('op','view')
    require(k in GAMES or k=='home','Такого стола нет')
    with closing(connect()) as db,db:
        db.execute('BEGIN' if op in ('view','book','archive') else 'BEGIN IMMEDIATE')
        row=db.execute('SELECT chat,state FROM rooms WHERE key=?' if k=='home' else 'SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()
        require(row,'Откройте /club в группе')
        chat=row[0]
        if k!='home' and op=='view' and bank.economy.started(db,chat):
            bank.economy.enter(db,chat,p,name,int(time.time()))
        if k=='home' and op in ('archive','book','invite','evening'):
            a['key']=key
            return book(db,chat,p,a)
        if k=='home' and op=='tour':
            return tourney.info(db,chat,p)
        if k=='home' and op=='season':
            # Новогодний сезон: hub state and its actions (open, reroll, claim, buy, boost)
            now=int(time.time())
            bank.ensure(db,chat,p,name)
            bank.daily(db,chat,p,now)
            return season.api(db,chat,p,a,now)
        if k=='home' and op=='duel':
            # Снежная дуэль: challenges, the duel screen and its picks (act view|challenge|accept|decline|cancel|ready|pick)
            import duel
            now=int(time.time())
            bank.ensure(db,chat,p,name)
            return duel.api(db,chat,p,a,now)
        if k=='home' and op=='quiet':
            game=a.get('game')
            require(game in NOTIFY,'Такой игры нет')
            if quiet(db,chat,game):db.execute('DELETE FROM club_quiet WHERE chat=? AND game=?',(chat,game))
            else:db.execute('INSERT INTO club_quiet VALUES(?,?)',(chat,game))
            return dict(quiet=muted(db,chat))
        if k=='home' and op=='unlock':
            game=a.get('game');item=a.get('item')
            require(game in MONEY and item in ('velvet','aura','spark','back'),'Стиль недоступен')
            require(not db.execute('SELECT 1 FROM club_skins WHERE chat=? AND uid=? AND game=? AND item=?',(chat,p,game,item)).fetchone(),'Уже в коллекции')
            account(db,chat,game,p,name)
            transfer(db,chat,game,p,-500,'Стиль стола · '+GAMES[game][0])
            db.execute('INSERT INTO club_skins VALUES (?,?,?,?)',(chat,p,game,item))
            return dict(ok=True)
        if k=='home':
            require(op=='view','Неизвестный запрос')
            bank.ensure(db,chat,p,name)
            bank.daily(db,chat,p,int(time.time()))
            tables=dict((x,json.loads(y)) for x,y in db.execute('SELECT game,body FROM club_tables WHERE chat=?',(chat,)))
            u=json.loads(row[1]);tables['uno']=dict(ps=u['players'],phase=u['phase'],photos=u.get('avatars',{}),names=u['names'],tour=u.get('tour'))
            return dict(economy=bank.economy.summary(db,chat,p,int(time.time())),tour=tourney.info(db,chat,p),season=season.brief(db,chat,p,int(time.time())),tables={x:dict(n=len(y['ps']),phase=y['phase'],mine=p in y['ps'],tour=bool(y.get('tour')),guests=[[y['names'].get(q,''),y.get('photos',{}).get(q,'')] for q in y['ps'][:5]]) for x,y in tables.items()},
                        wallets={x:wallet(db,chat,x,p)[0] for x in MONEY},safe=bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',chat,p),equip=bank.persona(db,chat,p),me=p,name=name,photo=photo,admin=is_admin(p))
        row=db.execute('SELECT body FROM club_tables WHERE chat=? AND game=?',(chat,k)).fetchone()
        s=json.loads(row[0]) if row else table(k)
        now=time.time()
        if len(presence9)>500:
            for i,t in presence9.copy().items():
                if now-t>60:presence9.pop(i,None)
        presence9[chat,k,p]=now
        users=[q for q in s['ps'] if now-presence9.get((chat,k,q),0)<43]
        moved=timeout(db,chat,key,s) if op=='view' else None
        if moved:s=moved
        if op=='view' and not moved and (k not in MONEY or 'balance11' not in a or a.get('balance11')==wallet(db,chat,k,p)[0]) and a.get('online',users)==users and a.get('rev')==s['rev'] and a.get('day')==today() and a.get('rx')==(s.get('reaction') or [0,0,None])[2]:
            idle=time.time()-s.get('touched',time.time())
            can_clear=s['phase']=='lobby' and s['ps'] and idle>=1800
            can_close=s['phase']=='game' and p in s['ps'] and idle>=86400
            if a.get('expired') or not (can_clear or can_close):return dict(same=True)
        if op=='quick':
            require(p in s['ps'] and s['phase']=='game','Доступно игрокам')
            require(a.get('emoji') in ['👍','😂','👏','😮','🔥','🤦','🤡','🤝','💀','😡','🐀','👑'],'Выбери реакцию')
            now=time.time()
            require(now-s.setdefault('_quick',{}).get(p,0)>=3,'Подожди три секунды')
            s['_quick'][p]=now;s['reaction']=[p,a['emoji'],now]
            db.execute('UPDATE club_tables SET body=? WHERE chat=? AND game=?',(json.dumps(s,ensure_ascii=False),chat,k))
            return view(db,chat,s,p)
        if op!='view':
            require(a.get('rev')==s['rev'],'Стол обновился, проверьте ход')
            if op=='join' and photo:db.execute('INSERT OR REPLACE INTO club_photos VALUES(?,?,?)',(chat,p,photo))
            s=play(db,chat,key,s,p,name,a,photo)
        v=view(db,chat,s,p)
        if moved:v['moved10']=True
        return v


def play(db,chat,key,s,p,name,a,photo=''):
    k=s['k'];op=a['op']
    before=s['log'][:],s.get('previous')
    old_phase=s['phase']
    s=transition(db,chat,key,s,p,name,a,photo)
    if k=='city' and s['phase'] in ('game','done') and op in ('start','buy','bid','end','accept','pay','build','pass','vote','roll','broke'):
        curve=s.setdefault('_curve9',[])
        values=[s['cash'][q]+sum(LOTS[i][2]//(2 if s['pledge'][i] else 1)+LOTS[i][4]*s['build'][i] for i in portfolio(s,q)) for q in s['ps']]
        if not curve or values!=curve[-1]:curve.append(values)
        if len(curve)>80:del curve[1:40:2]
    if (old_phase=='game' or op=='start') and s['phase'] in ('game','done'):
        trace(db,chat,s,p,op,before)
    if old_phase=='game' and s['phase']=='lobby':
        db.execute('DELETE FROM club_replay WHERE chat=? AND game=? AND match NOT IN (SELECT match FROM club_archive WHERE chat=? AND game=?)',(chat,k,chat,k))
    if op not in ('vote','cancel','bonus'):s['touched']=int(time.time())
    if s['phase']=='game':
        # The turn clock restarts when the turn passes on or the player to move makes a real move.
        # Votes, reactions and cancel toggles never buy time, or a losing player could hold the table
        # until it expires and refunds every buy-in.
        clock=s.get('clock10');now_actor=actor(s)
        if not clock or clock['p']!=now_actor or (clock['p']==p and op not in CLOCKLESS):s['clock10']=dict(p=now_actor,at=time.time())
    else:s.pop('clock10',None)
    news=s.pop('_news',None)
    if news and s['phase']=='game' and not quiet(db,chat,k):
        db.execute('INSERT INTO club_messages(chat,game,room,text) VALUES(?,?,?,?)',(chat,k,key,'P28  /  Мафия\n'+'\n'.join(news)))
    s['rev']+=1
    db.execute('INSERT OR REPLACE INTO club_tables VALUES(?,?,?)',(chat,k,json.dumps(s,ensure_ascii=False,separators=(',',':'))))
    return s

# Turn timer: once the player to move has been idle for the chosen time, the server makes a safe move for them.
TIMER={'poker':60,'21':60,'durak':60,'nard':90,'city':90,'mafia':mafia.DAY,'bag':bag.TURN}
TIMERS=[0,30,60,90,120]
CLOCKLESS={'cancel','vote','bonus','quick','expire','clear','config10','stake','cheat'}
def limit10(s):
    # A table with wallet buy-ins always runs a turn clock, so nobody can stall it into a refund.
    return s.get('timer10',TIMER[s['k']]) or (TIMER[s['k']] if paid_table(s) else 0)
def overdue(s,now):
    if s['phase']!='game' or not limit10(s) or not s.get('clock10'):return None
    p=s['clock10']['p']
    return p if p==actor(s) and now>=s['clock10']['at']+limit10(s) else None
def auto_op(s,p):
    ops=legal(s,p);k=s['k']
    if k in ('21','bag'):return 'stand' if 'stand' in ops else None
    if k=='poker':return 'call' if ops.get('call')=='Чек' else 'fold' if 'fold' in ops else None
    if k=='durak':
        for o in ('take','pass'):
            if o in ops:return o
        attack=[o for o in ops if o.startswith('atk:')]
        return min(attack,key=lambda o:(o[-1]==s['trump'][1],RANKS.index(o[4])),default=None)
    if k=='nard':
        return next((o for o in ops if o=='roll' or o.startswith('mv:')),'end' if 'end' in ops else None)
    for o in ('pass','reject','roll','auction','end','pay'):
        if o in ops:return o
    return next((o for o in ops if o.startswith(('mort:','sell:'))),'broke' if 'broke' in ops else None)
def timeout(db,chat,key,s):
    """Play for an idle player while it stays their turn (dice, then each checker). Returns the new state or None."""
    if s['k']=='mafia':
        # Mafia phases run on one shared clock: when it runs out the night or the vote closes.
        return play(db,chat,key,s,'@timer','Таймер',dict(op='tick',rev=s['rev'])) if mafia.due(s,time.time()) else None
    p=overdue(s,time.time())
    if not p:return None
    name=s['names'].get(p,'Игрок');say(s,name+' · время хода вышло')
    for _ in range(40):
        op=auto_op(s,p)
        if not op:
            # Nothing safe to play: give the turn a fresh clock instead of retrying on every visit.
            s['clock10']=dict(p=actor(s),at=time.time());s['rev']+=1
            db.execute('INSERT OR REPLACE INTO club_tables VALUES(?,?,?)',(chat,s['k'],json.dumps(s,ensure_ascii=False,separators=(',',':'))))
            break
        s=play(db,chat,key,s,p,name,dict(op=op,rev=s['rev']))
        if s['phase']!='game' or actor(s)!=p:break
    return s

# Club records contain public moves and revealed cards only.
def trace(db,chat,s,p,op,startlog):
    if op in ('cancel','vote') and s['phase']!='done':return
    if op=='start':
        s['match']=s['rev']+1
        db.execute('DELETE FROM club_replay WHERE chat=? AND game=? AND match=0',(chat,s['k']))
    if 'match' not in s:s['match']=s['rev']+1
    frame={k:s[k] for k in ('pairs','board','bets','cash','pos','build','owners','dice','rows','trump','show','why','winners','outcomes','five','paid','stake','bankValue','previous','scores','state','mitten','last') if k in s and (k!='previous' or s.get('previous')!=startlog[1])}
    if s['k']=='21':frame['bank']=s['_bank'] if s['phase']=='done' else s['_bank'][:1]
    if '_hands' in s:frame['counts']={q:len(h) for q,h in s['_hands'].items()}
    if s['k']=='bag' and '_bag' in s:frame['bag']=bag.counts(s['_bag'])
    prefix=startlog[0]
    while prefix and s['log'][:len(prefix)]!=prefix:prefix=prefix[1:]
    text=' · '.join(s['log'][len(prefix):]) or {'end':'Конец хода','undo':'Отмена','pass':'Пас','trade':'Предложение','reject':'Отказ','vote':'Подсчёт'}.get(op,'Ход')
    if s['k']=='poker' and 'show' in frame:frame['reasons']=s.get('reasons',{})
    frame.update(p=p,text=text,turn=actor(s))
    db.execute('INSERT INTO club_replay VALUES(?,?,?,?,?)',(chat,s['k'],s['match'],s['rev']+1,zlib.compress(json.dumps(frame,ensure_ascii=False).encode(),1)))

def remember(db,chat,s):
    k=s['k'];mid=s['rev']+1
    s['recordId']=mid
    body={key:s[key] for key in ('names','ps','winners','loser','stake','paid','mapid','local','outcomes','why','five','pots','board','show','reasons','bets','refund','trades','income','out','variant','cheat','owners','build','worth','cash','pledge','edition','previous','reveal','dead','side','night','scores','state','before','draws') if key in s}
    body.update(match=s.get('match',mid),id=mid,k=k,day=today(),time=int(time.time()))
    for field in ('rake11','hands10','scores10','rounds10','pack10','teams10','long10','target10','black10','series10','trumpSeen'):
        if field in s:body[field]=s[field]
    if k=='21':body.update(fees11=s.get('_fees11',{}),splits11=s.get('_split11',{}))
    if k=='21':body['totals']={q:score21(s,h) for q,h in s['_hands'].items()}
    if k=='durak':body['fair9']=s.get('_fair9',{})
    if k=='city':
        body['assets']={q:sum(LOTS[i][2]+s['build'][i]*LOTS[i][4] for i in portfolio(s,q)) for q in s['ps']}
    db.execute('INSERT INTO club_archive VALUES(?,?,?,?,?,?)',(chat,k,mid,body['match'],today(),json.dumps(body,ensure_ascii=False,separators=(',',':'))))
    db.execute('DELETE FROM club_replay WHERE chat=? AND game=? AND match NOT IN (SELECT match FROM club_archive WHERE chat=? AND game=? ORDER BY rev DESC LIMIT 20)',(chat,k,chat,k))
    if k=='city':
        top=sorted(s['ps'],key=lambda x:-s.get('income',{}).get(x,0))
        wins_by_seat={q:Counter() for q in s['ps']}
        for city_id,winners in db.execute("SELECT json_extract(body,'$.mapid'),json_extract(body,'$.winners') FROM club_archive WHERE chat=? AND game='city'",(chat,)):
            for q in json.loads(winners):
                if q in wins_by_seat:wins_by_seat[q][city_id]+=1
        for q in s['ps']:
            awards=[];wins=wins_by_seat[q]
            if wins['iva']>=5:awards.append('Хозяин Иваново')
            if all(wins[i] for i in CITIES):awards.append('Путешественник')
            if s.get('trades',{}).get(q,0)>=10:awards.append('Переговорщик')
            if top[0]==q and s.get('income',{}).get(q,0)>0:awards.append('Рантье')
            if body['assets'][q] and body['assets'][q]==max(body['assets'].values()):awards.append('Олигарх')
            if s['out'] and q==s['out'][0]:awards.append('Первый банкрот')
            for award in awards:
                db.execute('INSERT OR IGNORE INTO club_awards VALUES(?,?,?,?)',(chat,q,award,today()))
        if not quiet(db,chat,'city'):db.execute('INSERT INTO club_postcards(chat,rev) VALUES(?,?)',(chat,mid))

def book(db,chat,p,a):
    k=a.get('game')
    if a['op']=='archive':
        require(k in GAMES and type(a.get('id'))==int,'Выбери партию')
        row=db.execute('SELECT body FROM club_archive WHERE chat=? AND game=? AND rev=?',(chat,k,a['id'])).fetchone()
        require(row,'Запись не найдена')
        item=json.loads(row[0])
        item['frames']=[json.loads(zlib.decompress(b)) for b, in db.execute('SELECT data FROM club_replay WHERE chat=? AND game=? AND match=? ORDER BY rev',(chat,k,item['match']))]
        return item
    more10={};cheats10={};bust10=Counter();mars10=Counter()
    folks={};records=[];daily={};h2h={};stats={};maps={}
    def member(q,n):
        return folks.setdefault(q,dict(id=q,name=n,games=0,wins=0))
    def add(q,n,k,g,w):
        r=member(q,n);r['games']+=g;r['wins']+=w
        if q==p:stats[k]=[g,w]
        return r
    for g,q,n,total,w,day,losses in db.execute('SELECT game,uid,name,games,wins,day,losses FROM club_players WHERE chat=?',(chat,)):
        r=add(q,n,g,total,w)
        if g=='city':r['city']=nameplate(losses if day==today() else 0)
    for q,g,w,n,b in db.execute("SELECT uid,game,wins,games,balance FROM club_players WHERE chat=?",(chat,)):
        more10.setdefault(q,{})[g]=[n,w,b]
    for q,n,w,d,l,g in db.execute('SELECT s.uid,s.name,s.wins,s.day,s.losses,(SELECT COUNT(*) FROM rounds r WHERE r.chat=s.chat AND r.uid=s.uid) FROM scores s WHERE chat=?',(chat,)):
        more10.setdefault(q,{})['uno']=[g,w,0]
        r=add(q,n,'uno',g,w);r['title']=nameplate(l if d==today() else 0)
    for q,url in db.execute('SELECT uid,photo FROM avatars WHERE chat=?',(chat,)):
        if q in folks:folks[q]['photo']=url
    for q,url in db.execute('SELECT uid,photo FROM club_photos WHERE chat=?',(chat,)):
        if q in folks:folks[q]['photo']=url
    if a['op']=='invite':
        q=a.get('q')
        require(k in (*GAMES,'uno') and q in folks and q!=p and p in folks,'Проверь участников')
        require(db.execute('SELECT 1 FROM club_invites WHERE chat=? AND (sender=? OR target=?) AND ts>?',(chat,p,q,int(time.time())-90)).fetchone() is None,'Следующий вызов через полторы минуты')
        db.execute('INSERT OR REPLACE INTO club_invites VALUES(?,?,?,?)',(chat,p,q,int(time.time())))
        text=folks[q]['name']+', '+folks[p]['name']+' приглашает за стол · '+('Уно' if k=='uno' else GAMES[k][0])
        db.execute('INSERT INTO club_messages(chat,game,room,text) VALUES(?,?,?,?)',(chat,k,a['key'],text))
        return dict(ok=True)
    from datetime import date,timedelta
    current=date.fromisoformat(today())
    monday=(current-timedelta(days=current.weekday())).isoformat()
    month={};week={};rivals={};leaders={};totals=Counter()
    def game(day,k,ps,win):
        for period,first in ((month,current.replace(day=1).isoformat()),(week,monday)):
            if day>=first:
                for q in ps:
                    count=period.setdefault(q,[0,0]);count[0]+=1;count[1]+=int(q in win)
        if day==today():
            totals[k]+=1
            leaders.setdefault(k,Counter()).update(win)
        if day==today():
            for q in ps:
                count=daily.setdefault(q,[0,0]);count[0]+=1;count[1]+=int(q in win)
        if p in ps:
            for q in ps:
                if q==p:continue
                pair=rivals.setdefault(q,[0,0,0]);pair[0]+=1;pair[1]+=int(p in win and q not in win);pair[2]+=int(q in win and p not in win)
    for day,raw in db.execute('SELECT day,body FROM album WHERE chat=? ORDER BY rev DESC',(chat,)):
        m=json.loads(raw);w=m.get('winners') or m['places'][:1]
        if m.get('mode')=='duo':
            for q,n in m['names'].items():
                added=add(q,n,'duo',1,int(q in w))
                if q==p:
                    prev=h2h.setdefault('duo',[0,0]);prev[0]+=1;prev[1]+=int(q in w)
        game(day,'uno',m['names'],w)
    stats.update(h2h)
    for raw, in db.execute('SELECT body FROM club_archive WHERE chat=? ORDER BY day DESC,rowid DESC',(chat,)):
        m=json.loads(raw);k=m['k'];w=m['winners'];day=m['day'];game(day,k,m['ps'],w)
        for q,(ok,detected) in m.get('fair9',{}).items():
            pair=cheats10.setdefault(q,[0,0]);pair[0]+=ok;pair[1]+=detected
        for q,score in m.get('totals',{}).items():bust10[q]+=int(score>21)
        for q,n in m.get('rounds10',[]):mars10[q]+=int(n==2)
        if k=='city' and p in m['ps']:
            count=maps.setdefault(m.get('mapid','old'),[0,0]);count[0]+=1;count[1]+=int(p in w)
        if len(records)<60 or (p in m['ps'] and sum(x['mine'] for x in records)<10):
            records.append(dict(day=day,k=k,id=m['id'],mine=p in m['ps'],win=', '.join(m['names'][q] for q in w) or ('Банк' if k=='21' else 'Ничья'),city=m.get('edition',{}).get('name')))
    if a['op']=='evening':
        require(p in folks and daily,'Сегодня ещё нет завершённых встреч')
        require(db.execute('SELECT 1 FROM club_invites WHERE chat=? AND sender=? AND ts>?',(chat,'evening',int(time.time())-300)).fetchone() is None,'Итоги уже отправлены за последние пять минут')
        db.execute('INSERT OR REPLACE INTO club_invites VALUES(?,?,?,?)',(chat,'evening','all',int(time.time())))
        lines=['P28 · Итоги вечера · '+today(),str(sum(totals.values()))+' партий']
        for k,r in leaders.items():
            top=max(r.values(),default=0)
            if top:lines.append(('Уно' if k=='uno' else GAMES[k][0])+' · '+', '.join(folks[q]['name'] for q,w in r.items() if w==top and q in folks)+' · '+str(top))
        lines.append('Игрок · победы / партии')
        lines.extend(folks[q]['name']+' · '+str(w)+' / '+str(n) for q,(n,w) in sorted(daily.items(),key=lambda x:-x[1][1]) if q in folks)
        db.execute('INSERT INTO club_messages(chat,game,room,text) VALUES(?,?,?,?)',(chat,'home',a['key'],'\n'.join(lines)[:3800]))
        return dict(ok=True)
    return dict(quiet=muted(db,chat),more10=more10,bust10=bust10,mars10=mars10,cheats10=cheats10,week=week,month=month,sportWins=db.execute("SELECT COUNT(*) FROM sp_slip WHERE c=? AND u=? AND pay>stake",(chat,p)).fetchone()[0],people=sorted(folks.values(),key=lambda x:-x['wins']),stats=stats,rivals=rivals,daily=daily,maps=maps,
                records=records,awards=[r for r, in db.execute('SELECT award FROM club_awards WHERE chat=? AND uid=?',(chat,p))],
                skins={k:[i for i, in db.execute('SELECT item FROM club_skins WHERE chat=? AND uid=? AND game=?',(chat,p,k))] for k in MONEY})

