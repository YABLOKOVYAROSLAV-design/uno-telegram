"""P28 club. Server-authoritative tables. No client-supplied scores or cards."""
from collections import Counter
from contextlib import closing
from functools import lru_cache
from itertools import combinations
import json
import time
from game import require, today, TITLES, rng

GAMES = {'durak':('Дурак',2,6),'poker':('Покер',2,9),'21':('21 очко',1,6),
         'nard':('Нарды',2,2),'city':('Кварталы',2,6)}
MONEY = {'durak':'Козыри','poker':'Фишки','21':'Жетоны'}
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

def start21(s):
    d=deck(True)
    s.update(_deck=d,_hands={q:[d.pop(),d.pop()] for q in s['ps']},_bank=[d.pop(),d.pop()],turn=s['ps'][0])
    advance21(s)

def advance21(s):
    ps=s['ps']
    while s['turn'] and (points(s['_hands'][s['turn']])>=21 or not s['_deck']):
        i=ps.index(s['turn'])+1
        s['turn']=ps[i] if i<len(ps) else None
    if s['turn']:return
    bank=s['_bank']
    while points(bank)<17 and s['_deck']:bank.append(s['_deck'].pop())
    b=strength(bank)
    pay=by(s)
    for q,h in s['_hands'].items():
        v=strength(h)
        pay[q]=s['stake']*(0 if v<0 or v<b else 1 if v==b else 2)
    say(s,'Банк · '+str(points(bank)))
    finish(s,[q for q in ps if pay[q]>s['stake']],pay)

def go21(s,p,op,a):
    h=s['_hands'][p]
    if op=='hit':
        h.append(s['_deck'].pop())
        say(s,s['names'][p]+' берёт карту')
    else:
        say(s,s['names'][p]+' · хватит')
        i=s['ps'].index(p)+1
        s['turn']=s['ps'][i] if i<len(s['ps']) else None
    advance21(s)

# Toss-in and transfer. Attackers pass in seat order, defence is per pair.
def durak_round(s,att,defender):
    s.update(att=att,defender=defender,turn=att,taking=False,pairs=[],passed=[],
             limit=min(6,len(s['_hands'][defender])),mode='attack')

def startdurak(s):
    d=deck(True)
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
                    if beats(c,x,s['trump'][1]):ops[f'beat:{c}:{i}']='Бить '+label(x)
        n=after(s['ps'],p,s['active'])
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
    flat=[c for pair in s['pairs'] for c in pair if c]
    if s['taking']:
        h[f].extend(flat);say(s,s['names'][f]+' забирает · '+str(len(flat)))
    else:
        s['discard']+=len(flat);say(s,'Бито · '+str(len(flat)))
    j=ps.index(s['att'])
    order=[q for q in ps[j:]+ps[:j] if q!=f]+[f]
    for q in order:
        while d and len(h[q])<6:h[q].append(d.pop())
    s['pairs']=[]
    s['out'].extend(q for q in order if not h[q])
    s['active']=[q for q in ps if h[q]]
    active=s['active']
    if len(active)<=1:
        if not active:finish(s,[],by(s,s['stake']));return
        pay=by(s);split(pay,s['out'],len(s['ps'])*s['stake'])
        say(s,'Дурак · '+s['names'][active[0]])
        finish(s,s['out'],pay,active[0]);return
    q=after(ps,f,active) if s['taking'] or f not in active else f
    durak_round(s,q,after(ps,q,active))

def durak_throw(s):
    ps=s['active'];i=ps.index(s['att'])
    s['mode']='attack'
    for q in ps[i:]+ps[:i]:
        if q==s['defender'] or q in s['passed']:continue
        if len(durak_ops(s,q))>1:
            s['turn']=q;return
    durak_end(s)

def godurak(s,p,op,a):
    h=s['_hands'][p];parts=op.split(':');name=s['names'][p]
    if op=='take':
        s['taking']=True;say(s,name+' берёт · можно подкинуть')
    elif op=='pass':
        s['passed'].append(p)
    else:
        c=parts[1];h.remove(c);say(s,name+' · '+label(c));s['passed']=[]
        if parts[0]=='beat':s['pairs'][int(parts[2])][1]=c
        else:
            s['pairs'].append([c,None])
            if parts[0]=='send':
                n=after(s['ps'],p,s['active'])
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
    w=[]
    i=ps.index(s['dealer'])+1
    for level in sorted(set(s['bets'].values())-{0}):
        eligible=[q for q in ps[i:]+ps[:i] if s['bets'][q]>=level]
        pot=len(eligible)*(level-base);base=level
        pool=[q for q in eligible if q in live]
        if len(eligible)==1 or not pool:split(paid,eligible,pot);continue
        top=max(ranks[q] for q in pool)
        wins=[q for q in pool if ranks[q]==top]
        split(paid,wins,pot);w.extend(wins)
        say(s,'Банк '+str(pot)+' · '+', '.join(s['names'][q] for q in wins))
    assert sum(paid.values())==len(ps)*s['stake']
    finish(s,list(dict.fromkeys(w)),paid)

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
    a=b=0
    while a==b:a,b=rng.randint(1,6),rng.randint(1,6)
    s.update(rows={p:row[:] for p in s['ps']},turn=s['ps'][a<b],dice=[a,b],rolled=[a,b],_undo=[])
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

def nard_ops(s,p):
    if not s['dice'] and not s['rolled']:return {'roll':'Бросить кости'}
    q=after(s['ps'],p,s['ps'])
    moves=routes(tuple(s['rows'][p]),tuple(s['rows'][q]),tuple(s['dice']))[1]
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
        s.update(dice=[],rolled=[],turn=q,_undo=[])
    elif op=='undo':
        s['rows'],s['dice']=s['_undo'].pop()
    else:
        i,j,d=map(int,op.split(':')[1:])
        b,c=next((x,y) for f,t,x,y in single(s['rows'][p],s['rows'][q],d) if (f,t)==(i,j))
        s['_undo'].append([s['rows'],s['dice'][:]])
        s['rows']={p:list(b),q:list(c)};s['dice'].remove(d)
        if not any(b):
            s['value']=1 if sum(c)<15 else 3 if any(c[18:]) else 2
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

def startcity(s):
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
    if not q or s['pledge'][i]:return 0
    n=sum(s['owners'][x]==q for x in DISTRICTS[g])
    if g==8:return 25*2**(n-1)
    if g==9:return (10 if n==2 else 4)*sum(s['dice'])
    if level:return r*[1,5,13,28,36,45][level]
    return r*(2 if n==len(DISTRICTS[g]) else 1)

def move(s,p,index):
    if index>=32:s['cash'][p]+=150;say(s,'Причал · +150')
    i=index%32;s['pos'][p]=i;s.update(mode='end',focus=i)
    name,g,*_=LOTS[i];say(s,s['names'][p]+' → '+name)
    if g>=0:
        q=s['owners'][i]
        if not q:s['mode']='buy'
        elif q!=p and rent(s,i):charge(s,p,rent(s,i),q)
    elif g==-7:lockup(s,p)
    elif g in (-3,-8):charge(s,p,200 if g==-3 else 100)
    elif g in (-2,-5):
        d=int(g==-5);pack=s['_packs'][d];k=pack.pop(0)
        title,e,v=NEWS[d][k];say(s,title+(' · '+str(v) if e=='cash' else ''))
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
    say(s,'Аукцион · '+LOTS[i][0])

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
    if m=='end':ops['end']='Ещё бросок' if s['extra'] else 'Завершить ход'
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
    if op=='trade':exchange(s,p,a);return
    if m=='trade':
        t=s['offer'];q=t['to'];owner=s['turn']
        if op=='accept':
            cash[owner]-=t['n'];cash[q]+=t['n']
            if t['give'] is not None:owners[t['give']]=q
            if t['get'] is not None:owners[t['get']]=owner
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
        k,v=op.split(':');j=int(v);name,g,c,r,b=LOTS[j]
        cash[p]+={'lift':-((c*55+99)//100),'mort':c//2,'build':-b,'sell':b//2}[k]
        if k in ('mort','lift'):s['pledge'][j]=k=='mort'
        else:s['build'][j]+=1 if k=='build' else -1
        say(s,s['names'][p]+' · '+name+' · '+{'lift':'выкуп','mort':'залог','build':'застройка','sell':'продажа'}[k]);return
    if op=='roll':rollcity(s,p)
    elif op=='end':cityturn(s)
    elif op=='buy':
        cash[p]-=LOTS[i][2];owners[i]=p;s['mode']='end';say(s,s['names'][p]+' покупает «'+LOTS[i][0]+'»')
    elif op=='auction':start_auction(s,i,after(ps,p,alive(s)))
    elif op in ('free','bail'):
        if op=='free':
            d,k=s['free'][p].pop();s['_packs'][d].append(k)
        else:cash[p]-=50
        s['jail'][p]=-1
    elif op=='pay':
        debt=s['debt'];s.update(debt=None,mode='end');charge(s,p,debt['n'],debt['to'])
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

START={'21':start21,'poker':startpoker,'durak':startdurak,'nard':startnard,'city':startcity}
GO={'21':go21,'poker':gopoker,'durak':godurak,'nard':gonard,'city':gocity}

def table(k,rev=0,button=0):
    return dict(k=k,rev=rev,button=button,phase='lobby',ps=[],names={},log=[],ready=[],abort=[],
                stake={'21':100,'durak':100,'poker':1000}.get(k,0),variant='throw',turn=None)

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
            if k in MONEY:ops['stake']='Взнос'
            if k=='durak':ops['variant']='Вариант'
            for q in ps[1:]:ops['kick:'+q]='Убрать'
            if len(ps)>=GAMES[k][1] and set(ps)==set(s['ready']):ops['start']='Начать партию'
        ops['ready']='Отменить готовность' if p in s['ready'] else 'Я готов'
        ops['leave']='Выйти'
        return ops
    if p not in ps:return {}
    if p==actor(s):
        if k=='21':ops={'hit':'Ещё карту','stand':'Хватит'}
        else:ops={'poker':poker_ops,'durak':durak_ops,'nard':nard_ops,'city':city_ops}[k](s,p)
    elif s.get('offer') and p==s['turn']:ops={'reject':'Отозвать'}
    if k=='city' and p in alive(s) and s['mode'] in ('roll','end'):
        ops['vote']='Отозвать голос за подсчёт' if p in s['votes'] else 'Закончить по капиталу'
    if time.time()-s.get('touched',time.time())>=86400:
        ops['expire']='Вернуть взносы и закрыть стол' if k in MONEY else 'Закрыть зависшую партию'
    ops['cancel']='Отозвать голос' if p in s['abort'] else 'Отменить партию'
    return ops

def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS club_tables(chat INTEGER,game TEXT,body TEXT NOT NULL,PRIMARY KEY(chat,game));
    CREATE TABLE IF NOT EXISTS club_players(chat INTEGER,game TEXT,uid TEXT,name TEXT,balance INTEGER CHECK(balance>=0),
        games INTEGER DEFAULT 0,wins INTEGER DEFAULT 0,day TEXT DEFAULT '',losses INTEGER DEFAULT 0,
        bonus TEXT DEFAULT '',PRIMARY KEY(chat,game,uid));
    CREATE TABLE IF NOT EXISTS club_messages(id INTEGER PRIMARY KEY,chat INTEGER,game TEXT,room TEXT,text TEXT,retry REAL DEFAULT 0);
    """)

def account(db,chat,k,p,name):
    db.execute("""INSERT INTO club_players(chat,game,uid,name,balance) VALUES(?,?,?,?,?)
      ON CONFLICT(chat,game,uid) DO UPDATE SET name=excluded.name""",(chat,k,p,name,10000 if k in MONEY else 0))

def wallet(db,chat,k,p):
    row=db.execute('SELECT balance,bonus FROM club_players WHERE chat=? AND game=? AND uid=?',(chat,k,p)).fetchone()
    return row or (10000,'')

def transfer(db,chat,k,p,n):
    cur=db.execute('UPDATE club_players SET balance=balance+? WHERE chat=? AND game=? AND uid=? AND balance+?>=0',(n,chat,k,p,n))
    require(cur.rowcount==1,'Недостаточно валюты у одного из участников')

def nameplate(n):return TITLES[min(len(TITLES)-1,n)]

def standings(db,chat,k):
    return [dict(id=q,name=n,games=g,wins=w,title=nameplate(l if day==today() else 0)) for q,n,g,w,day,l in db.execute(
        'SELECT uid,name,games,wins,day,losses FROM club_players WHERE chat=? AND game=? ORDER BY wins DESC,games,name',(chat,k))]

def settle_club(db,chat,key,s):
    k=s['k'];lines=['P28  /  '+GAMES[k][0]+' · итоги']
    for q in s['ps']:
        lost=int(s['loser']==q)
        db.execute("""UPDATE club_players SET games=games+1,wins=wins+?,losses=(CASE WHEN day=? THEN losses ELSE 0 END)+?,day=?
         WHERE chat=? AND game=? AND uid=?""",(int(q in s['winners']),today(),lost,today(),chat,k,q))
        transfer(db,chat,k,q,s['paid'][q])
        lines.append(('★ ' if q in s['winners'] else '')+s['names'][q]+(f"  {s['paid'][q]-s['stake']:+} {MONEY[k]}" if k in MONEY else ''))
    if k=='city':
        lines.append('Звания сегодня')
        lines.extend(x['name']+' · '+x['title'] for x in standings(db,chat,k) if x['id'] in s['ps'])
    if k=='21':lines.append('Банк · '+str(points(s['_bank'])))
    if k=='durak' and s['loser']:lines.append('Дурак · '+s['names'][s['loser']])
    db.execute('INSERT INTO club_messages(chat,game,room,text) VALUES(?,?,?,?)',(chat,k,key,'\n'.join(lines)[:3800]))

def transition(db,chat,key,s,p,name,a,photo=""):
    k=s['k'];op=a['op'];ps=s['ps'];money=k in MONEY
    if op=='bonus':
        require(money and s['phase']=='lobby','Пополнение доступно до партии')
        account(db,chat,k,p,name)
        balance,last=wallet(db,chat,k,p)
        require(balance<min(stakes(k)) and last!=today(),'Резерв доступен раз в день, если не хватает на минимальный взнос')
        db.execute('UPDATE club_players SET balance=balance+1000,bonus=? WHERE chat=? AND game=? AND uid=?',(today(),chat,k,p))
        return s
    require(op in legal(s,p),'Действие недоступно. Проверьте очередь.')
    if op=='clear':
        return table(k,s['rev'],s['button'])
    if op=='expire':
        for q in ps:transfer(db,chat,k,q,s['stake'])
        return table(k,s['rev'],s['button'])
    if op=='rematch':
        nxt=table(k,s['rev'],s['button']+1)
        nxt.update(ps=ps,names=s['names'],photos=s.get('photos',{}),variant=s['variant'],stake=s['stake'])
        say(nxt,'Реванш · подтвердите участие')
        return nxt
    if op=='again':
        return table(k,s['rev'],s['button']+1)
    if op=='join':
        account(db,chat,k,p,name);ps.append(p);s.setdefault('photos',{})[p]=photo;s['names'][p]=name;say(s,name+' за столом')
    elif op=='leave' or op.startswith('kick:'):
        q=p if op=='leave' else op.split(':')[1];ps.remove(q);s.get('photos',{}).pop(q,None);s['ready']=[];say(s,s['names'].pop(q)+' покидает стол')
    elif op=='stake':
        require(a.get('n') in stakes(k) and type(a.get('n'))==int,'Неверный взнос')
        s.update(stake=a['n'],ready=[])
    elif op=='variant':
        s.update(variant='throw' if s['variant']=='pass' else 'pass',ready=[])
    elif op=='ready':
        if p in s['ready']:s['ready'].remove(p)
        else:
            require(not money or wallet(db,chat,k,p)[0]>=s['stake'],'Недостаточно средств. Уменьшите взнос.')
            s['ready'].append(p)
    elif op=='start':
        for q in ps:transfer(db,chat,k,q,-s['stake'])
        say(s,'Партия началась')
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
            for q in ps:transfer(db,chat,k,q,s['stake'])
            return table(k,s['rev'],s['button'])
    else:
        if k=='city' and s['votes']:
            s['votes']=[]
            say(s,'Поле изменилось. Для итогов нужно новое голосование')
        GO[k](s,p,op,a)
    if s['phase']=='done':settle_club(db,chat,key,s)
    return s

def stakes(k):return [500,1000,2000,5000] if k=='poker' else [50,100,250,500]

def view(db,chat,s,p):
    k=s['k'];done=s['phase']=='done'
    v={key:val for key,val in s.items() if not key.startswith('_')}
    v.update(me=p,actor=actor(s),ops=legal(s,p),day=today())
    if k in MONEY:
        n,last=wallet(db,chat,k,p)
        v.update(balance=n,unitName=MONEY[k],stakes=stakes(k))
        if n<min(stakes(k)) and last!=today() and s['phase']=='lobby':v['ops']['bonus']='Резерв +1 000'
    if k=='city' or s['phase']!='game':v['ranking']=standings(db,chat,k)
    if '_hands' in s:
        v['hand']=s['_hands'].get(p,[]);v['counts']={q:len(h) for q,h in s['_hands'].items()}
        v['left']=len(s['_deck'])
        if k=='21':
            v['bank']=s['_bank'] if done else s['_bank'][:1]
            v['points']=points(v['hand'])
            if done:v.update(show=s['_hands'],totals={q:points(h) for q,h in s['_hands'].items()},bankValue=points(s['_bank']))
    return v

def transact(connect,auth,a):
    key,p,name,photo=auth(a['auth']);k=a['k'];op=a.get('op','view')
    require(k in GAMES or k=='home','Такого стола нет')
    with closing(connect()) as db,db:
        if op!='view':db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT chat,state FROM rooms WHERE key=?' if k=='home' else 'SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()
        require(row,'Откройте /club в группе')
        chat=row[0]
        if k=='home':
            tables=dict((x,json.loads(y)) for x,y in db.execute('SELECT game,body FROM club_tables WHERE chat=?',(chat,)))
            u=json.loads(row[1]);tables['uno']=dict(ps=u['players'],phase=u['phase'])
            return dict(tables={x:dict(n=len(y['ps']),phase=y['phase'],mine=p in y['ps']) for x,y in tables.items()},
                        wallets={x:wallet(db,chat,x,p)[0] for x in MONEY},me=p,name=name)
        row=db.execute('SELECT body FROM club_tables WHERE chat=? AND game=?',(chat,k)).fetchone()
        s=json.loads(row[0]) if row else table(k)
        if op=='view' and a.get('rev')==s['rev'] and a.get('day')==today():
            idle=time.time()-s.get('touched',time.time())
            can_clear=s['phase']=='lobby' and s['ps'] and idle>=1800
            can_close=s['phase']=='game' and p in s['ps'] and idle>=86400
            if a.get('expired') or not (can_clear or can_close):return dict(same=True)
        if op!='view':
            require(a.get('rev')==s['rev'],'Стол обновился, проверьте ход')
            s=transition(db,chat,key,s,p,name,a,photo)
            if op not in ('vote','cancel','bonus'):s['touched']=int(time.time())
            s['rev']+=1
            db.execute('INSERT OR REPLACE INTO club_tables VALUES(?,?,?)',(chat,k,json.dumps(s,ensure_ascii=False,separators=(',',':'))))
        return view(db,chat,s,p)

