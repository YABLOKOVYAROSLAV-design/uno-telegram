"""Non-monetary competitions, settled from the same feed as the sport centre."""
import json
from datetime import datetime
import bank
from sports_provider import score_pair


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS arena_week(c INTEGER,w INTEGER,line TEXT,PRIMARY KEY(c,w));
    CREATE TABLE IF NOT EXISTS arena_score(c INTEGER,w INTEGER,u TEXT,picks TEXT,PRIMARY KEY(c,w,u));
    CREATE TABLE IF NOT EXISTS arena_duel(c INTEGER,w INTEGER,a TEXT,b TEXT,PRIMARY KEY(c,w,a,b));
    CREATE TABLE IF NOT EXISTS arena_mix(c INTEGER,w INTEGER,u TEXT,i INTEGER,body TEXT,PRIMARY KEY(c,w,u,i));
    CREATE TABLE IF NOT EXISTS sp_part(parent INTEGER PRIMARY KEY,child INTEGER UNIQUE,percent INTEGER);
    CREATE INDEX IF NOT EXISTS arena_time ON arena_week(w);
    CREATE INDEX IF NOT EXISTS arena_mix_time ON arena_mix(w);
    CREATE INDEX IF NOT EXISTS sp_user_time ON sp_slip(c,u,done);
    """)


def result(game,t):
    import sport
    i=game['id']
    x=sport.feed.events.get(i)
    if t<game['t']:
        return None
    if x and x['t']==game['t'] and x['l']==game['l'] and x.get('h')==game['h'] and x.get('a')==game['a']:
        if x['s']=='Finished':
            if i in sport.feed.regular:
                return sport.feed.regular[i]
            if x['l'] not in sport.KNOCKOUT and score_pair(x['score']) and x.get('sec',0)<=6000:
                return x['score']
        if x['s'] in ('Cancelled','Canceled','Postponed','Abandoned'):
            return []
    return [] if t>=game['t']+172800 else None


def resolve(db,t,pending):
    """Keep tournament-only match IDs in the shared retry queue."""
    for table,field in [('arena_week','line'),('arena_mix','body')]:
        for rowid,raw in db.execute(f'SELECT rowid,{field} FROM {table} WHERE w>=? AND w<=?',(bank.week(t)-604800,bank.week(t))).fetchall():
            data=json.loads(raw)
            changed=False
            for game in data if table=='arena_week' else [data]:
                if 'ft' in game:
                    continue
                ft=result(game,t)
                if ft is None:
                    pending.setdefault(game['id'],game['t'])
                else:
                    game['ft']=ft
                    changed=True
            if changed:
                db.execute(f'UPDATE {table} SET {field}=? WHERE rowid=?',(json.dumps(data),rowid))


def points(pred,ft):
    if not ft:
        return 0
    if pred==ft:
        return 5
    a,b=pred[0]-pred[1],ft[0]-ft[1]
    return 3 if a==b else 2 if a*b>0 else 0


def bracket(players,games):
    """First eight entrants, byes for uneven rounds, then exact hits and earlier entry."""
    if len(players)<2:
        return []
    players=players[:8]
    rounds=[]
    count=(len(players)-1).bit_length()
    for r in range(count):
        start,end=r*len(games)//count,(r+1)*len(games)//count
        finished=all('ft' in g for g in games[start:end])
        pairs=[]
        winners=[]
        split=1<<(count-r-1)
        def key(p):
            scores=p['scores'][start:end]
            return sum(scores),scores.count(5),-p['seed']
        for j in range(split):
            a=players[j]
            b=players[2*split-1-j] if 2*split-1-j<len(players) else None
            winner=a if not b else max(a,b,key=key) if finished else None
            if winner:
                winners.append(winner)
            pairs.append([a['name'],key(a)[0],b['name'] if b else None,key(b)[0] if b else None,winner['name'] if winner else None])
        rounds.append(dict(start=start+1,end=end,pairs=pairs))
        if not finished:
            break
        players=winners
    return rounds


def fixture(x):
    return {k:x[k] for k in ('id','t','l','h','a')}


def contest(db,c,u,q,t):
    import sport,city
    check=sport.check
    current=bank.week(t)
    w=current-604800 if q.get('previous') is True else current
    users=dict(db.execute('SELECT u,n FROM sp_people WHERE c=?',(c,)))
    raw=bank.first(db,'SELECT line FROM arena_week WHERE c=? AND w=?',c,w)
    games=json.loads(raw) if raw else []
    if not raw and w==current:
        options=sorted((x for x in sport.feed.events.copy().values() if x.get('s')=='NotStarted'
            and t+1800<x['t']<w+604800 and 0<=t-x.get('seen',0)<1800),key=lambda x:(x['t'],x['id']))
        if len(options)>=5:
            games=[fixture(x) for x in options[:5]]
    can=bool(games and t<games[0]['t']-60 and w==current)
    op=q.get('arena')
    if op in ('predict','duel'):
        check(can and q.get('ids')==[g['id'] for g in games] and q.get('week')==w,'Пятёрка изменилась или приём закрыт')
        if op=='predict':
            picks=q.get('scores')
            check(type(picks) is list and len(picks)==5 and all(type(p) is list and len(p)==2 and all(type(v) is int and 0<=v<=30 for v in p) for p in picks),'Укажите пять счетов')
            for g in games:
                x=sport.feed.events.get(g['id'])
                check(x and x['s']=='NotStarted' and fixture(x)==g and 0<=t-x['seen']<1800,'Матч уже идёт или данные устарели')
            db.execute('INSERT OR IGNORE INTO arena_week VALUES(?,?,?)',(c,w,json.dumps(games)))
            db.execute('INSERT INTO arena_score VALUES(?,?,?,?) ON CONFLICT(c,w,u) DO UPDATE SET picks=excluded.picks',(c,w,u,json.dumps(picks)))
        else:
            peer=q.get('peer')
            check(isinstance(peer,str) and peer!=u and peer in users and bank.first(db,'SELECT 1 FROM arena_score WHERE c=? AND w=? AND u=?',c,w,u),'Сначала сохраните прогнозы')
            db.execute('INSERT OR IGNORE INTO arena_duel VALUES(?,?,?,?)',(c,w,u,peer))
    if op=='mix':
        i=q.get('event')
        x=sport.feed.events.get(i) if type(i) is int else None
        check(w==current and x and x['s']=='NotStarted' and t+60<x['t']<w+604800 and sport.playable(x,t) and x['t']==q.get('start'),'Матч уже начался или недоступен')
        mids=q.get('markets')
        check(isinstance(mids,list) and 2<=len(mids)<=4 and all(type(m) is int and m in x['o'] and m in sport.MARKETS and m not in sport.EXTRA10 for m in mids),'Нужно 2–4 события основной линии')
        check(len({sport.MARKETS[m][0] for m in mids})==len(mids),'Выберите разные типы исходов')
        pick=dict(fixture(x),mids=mids)
        check(bank.first(db,'SELECT count(*) FROM arena_mix WHERE c=? AND w=? AND u=?',c,w,u)<20,'До 20 прогнозов в неделю')
        check(db.execute('INSERT OR IGNORE INTO arena_mix VALUES(?,?,?,?,?)',(c,w,u,i,json.dumps(pick))).rowcount,'Прогноз уже сохранён')
    players=[]
    for seed,(v,p) in enumerate(db.execute('SELECT u,picks FROM arena_score WHERE c=? AND w=? ORDER BY rowid',(c,w))):
        picks=json.loads(p)
        scores=[points(a,g.get('ft')) for a,g in zip(picks,games)]
        players.append(dict(id=v,name=users.get(v,'Игрок'),seed=seed,scores=scores,total=sum(scores),
                            picks=[p if v==u or t>=g['t'] else None for p,g in zip(picks,games)]))
    pairs=set(db.execute('SELECT a,b FROM arena_duel WHERE c=? AND w=? AND (a=? OR b=?)',(c,w,u,u)))
    mixes=[]
    for body, in db.execute('SELECT body FROM arena_mix WHERE c=? AND w=? AND u=? ORDER BY rowid DESC',(c,w,u)):
        g=json.loads(body)
        g['legs']=[[sport.MARKETS[m][3],sport.grade(m,*g['ft']) if g.get('ft') else None] for m in g['mids']]
        mixes.append(g)
    return dict(u=u,w=w,t=t,games=games,can=can,mixes=mixes,bracket=bracket(players,games),
                players=sorted(players,key=lambda p:(-p['total'],-p['scores'].count(5),p['seed'])),
                people=[dict(id=v,name=n,sent=(u,v) in pairs,received=(v,u) in pairs) for v,n in users.items() if v!=u],
                sponsors=city.sponsors(db,c,t) if bank.first(db,"SELECT 1 FROM sqlite_master WHERE name='city_group'") else [])


def analytics(db,c,u,period,t):
    start={'day':int(datetime.fromtimestamp(t,bank.MSK).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()),
           'week':bank.week(t),'month':t-30*86400,'all':0}.get(period,bank.week(t))
    records={}
    labels={'single':'Ординары','combo':'Экспрессы','system':'Системы'}
    net=peak=draw=0
    series=[0]
    def add(group,name):
        r=records.setdefault((group,name),dict(group=group,name=name,count=0,won=0,stake=0,net=0))
        r['count']+=1
        r['won']+=int(pay>s)
        r['stake']+=s
        r['net']+=pay-s
    prices=[]
    wallet_only=bank.economy.started(db,c)
    for s,k,pay,raw,own in db.execute("""SELECT b.stake,b.k,b.pay,b.legs,coalesce(f.own,0)
        FROM sp_slip b LEFT JOIN fund12 f USING(id) WHERE b.c=? AND b.u=? AND b.pay IS NOT NULL AND b.done>=? ORDER BY b.done,b.id""",(c,u,start)):
        legs=json.loads(raw)
        if wallet_only:pay-=max(0,pay-s)*bank.SPORT_FEE//100
        net+=pay-s
        peak=max(net,peak)
        draw=max(draw,peak-net)
        series.append(net)
        add('total','Все')
        add('type',labels['single' if len(legs)==1 else 'combo' if len(legs)==k else 'system'])
        add('fund','Кошелёк' if own==s else 'Смешанные' if own else 'Фрибет')
        leagues={l.get('league','Без лиги') for l in legs}
        add('league',next(iter(leagues)) if len(leagues)==1 else 'Несколько лиг')
        prices.extend(l['price'] for l in legs if l.get('price'))
    return dict(records=list(records.values()),draw=draw,series=series[-200:],mean=round(sum(prices)/len(prices),2) if prices else None)
