"""P28 Sport. Group-scoped play money only, no transfers."""
import os,time,json,asyncio,re,math,itertools
from datetime import datetime,timedelta,timezone
from collections import deque
from contextlib import closing,suppress
import aiohttp
from aiohttp import web
MSK=timezone(timedelta(hours=3))
SEED=100000
KEY=os.getenv('SSTATS_API_KEY','').strip()
COMMANDS='sport live matches balance bets sporttop sportme sporthistory sportall sportstatus'.split()
L={2:'Лига чемпионов',39:'АПЛ',140:'Ла Лига',135:'Серия А',78:'Бундеслига',61:'Лига 1',235:'РПЛ'}
IDS={11918:39,11922:140,11924:135,11916:78,11920:61,11935:235,**dict.fromkeys([113724,119726,119727,38720,15290,15870,34195,16128,34507,141754],2)}
def week(t):
    d=datetime.fromtimestamp(t,MSK)
    return int((d-timedelta(days=d.weekday())).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
def stamp(s):
    return int(datetime.fromisoformat(s.replace('Z','+00:00')).timestamp())
def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS sp_people(c INTEGER,u TEXT,n TEXT,PRIMARY KEY(c,u));
    CREATE TABLE IF NOT EXISTS sp_slip(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,w INTEGER,t INTEGER,nonce TEXT,k INTEGER,stake INTEGER,legs TEXT,pay INTEGER,done INTEGER, UNIQUE(c,u,nonce));
    CREATE INDEX IF NOT EXISTS sp_week ON sp_slip(c,w,u);
    CREATE INDEX IF NOT EXISTS sp_open ON sp_slip(pay);
    CREATE TABLE IF NOT EXISTS sp_sent(c INTEGER,w INTEGER,PRIMARY KEY(c,w));
    """)
# Market identifiers, verified against SStats Pari market-types.
MARKETS={
8250:('1X2', '1', None, 'П1'),
8253:('1X2', '2', None, 'П2'),
8256:('1X2', 'X', None, 'Х'),
62:('Handicap', 'Away', -3.0, 'Ф2 (-3)'),
63:('Handicap', 'Away', -2.5, 'Ф2 (-2.5)'),
64:('Handicap', 'Away', -2.0, 'Ф2 (-2)'),
65:('Handicap', 'Away', -1.5, 'Ф2 (-1.5)'),
66:('Handicap', 'Away', -1.0, 'Ф2 (-1)'),
67:('Handicap', 'Away', -0.5, 'Ф2 (-0.5)'),
68:('Handicap', 'Away', 0.0, 'Ф2 (0)'),
69:('Handicap', 'Away', 0.5, 'Ф2 (0.5)'),
70:('Handicap', 'Away', 1.0, 'Ф2 (1)'),
71:('Handicap', 'Away', 1.5, 'Ф2 (1.5)'),
72:('Handicap', 'Away', 2.0, 'Ф2 (2)'),
73:('Handicap', 'Away', 2.5, 'Ф2 (2.5)'),
74:('Handicap', 'Away', 3.0, 'Ф2 (3)'),
143:('Handicap', 'Home', -3.0, 'Ф1 (-3)'),
144:('Handicap', 'Home', -2.5, 'Ф1 (-2.5)'),
145:('Handicap', 'Home', -2.0, 'Ф1 (-2)'),
146:('Handicap', 'Home', -1.5, 'Ф1 (-1.5)'),
147:('Handicap', 'Home', -1.0, 'Ф1 (-1)'),
148:('Handicap', 'Home', -0.5, 'Ф1 (-0.5)'),
149:('Handicap', 'Home', 0.0, 'Ф1 (0)'),
150:('Handicap', 'Home', 0.5, 'Ф1 (0.5)'),
151:('Handicap', 'Home', 1.0, 'Ф1 (1)'),
152:('Handicap', 'Home', 1.5, 'Ф1 (1.5)'),
153:('Handicap', 'Home', 2.0, 'Ф1 (2)'),
154:('Handicap', 'Home', 2.5, 'Ф1 (2.5)'),
155:('Handicap', 'Home', 3.0, 'Ф1 (3)'),
213:('Total', 'Over', 0.5, 'ТБ (0.5)'),
214:('Total', 'Over', 1.0, 'ТБ (1)'),
215:('Total', 'Over', 1.5, 'ТБ (1.5)'),
216:('Total', 'Over', 2.0, 'ТБ (2)'),
217:('Total', 'Over', 2.5, 'ТБ (2.5)'),
218:('Total', 'Over', 3.0, 'ТБ (3)'),
219:('Total', 'Over', 3.5, 'ТБ (3.5)'),
220:('Total', 'Over', 4.0, 'ТБ (4)'),
221:('Total', 'Over', 4.5, 'ТБ (4.5)'),
222:('Total', 'Over', 5.0, 'ТБ (5)'),
223:('Total', 'Over', 5.5, 'ТБ (5.5)'),
224:('Total', 'Over', 6.0, 'ТБ (6)'),
225:('Total', 'Over', 6.5, 'ТБ (6.5)'),
288:('Total', 'Under', 0.5, 'ТМ (0.5)'),
289:('Total', 'Under', 1.0, 'ТМ (1)'),
290:('Total', 'Under', 1.5, 'ТМ (1.5)'),
291:('Total', 'Under', 2.0, 'ТМ (2)'),
292:('Total', 'Under', 2.5, 'ТМ (2.5)'),
293:('Total', 'Under', 3.0, 'ТМ (3)'),
294:('Total', 'Under', 3.5, 'ТМ (3.5)'),
295:('Total', 'Under', 4.0, 'ТМ (4)'),
296:('Total', 'Under', 4.5, 'ТМ (4.5)'),
297:('Total', 'Under', 5.0, 'ТМ (5)'),
298:('Total', 'Under', 5.5, 'ТМ (5.5)'),
299:('Total', 'Under', 6.0, 'ТМ (6)'),
300:('Total', 'Under', 6.5, 'ТМ (6.5)'),
8259:('BTS', 'Yes', None, 'Обе забьют · да'),
8262:('BTS', 'No', None, 'Обе забьют · нет'),
4369:('HomeTeamTotal', 'Over', 0.5, 'ИТ1Б (0.5)'),
4370:('HomeTeamTotal', 'Over', 1.0, 'ИТ1Б (1)'),
4371:('HomeTeamTotal', 'Over', 1.5, 'ИТ1Б (1.5)'),
4372:('HomeTeamTotal', 'Over', 2.0, 'ИТ1Б (2)'),
4373:('HomeTeamTotal', 'Over', 2.5, 'ИТ1Б (2.5)'),
4374:('HomeTeamTotal', 'Over', 3.0, 'ИТ1Б (3)'),
4375:('HomeTeamTotal', 'Over', 3.5, 'ИТ1Б (3.5)'),
4376:('HomeTeamTotal', 'Over', 4.0, 'ИТ1Б (4)'),
4377:('HomeTeamTotal', 'Over', 4.5, 'ИТ1Б (4.5)'),
4378:('HomeTeamTotal', 'Over', 5.0, 'ИТ1Б (5)'),
4379:('HomeTeamTotal', 'Over', 5.5, 'ИТ1Б (5.5)'),
4380:('HomeTeamTotal', 'Over', 6.0, 'ИТ1Б (6)'),
4381:('HomeTeamTotal', 'Over', 6.5, 'ИТ1Б (6.5)'),
4414:('HomeTeamTotal', 'Under', 0.5, 'ИТ1М (0.5)'),
4415:('HomeTeamTotal', 'Under', 1.0, 'ИТ1М (1)'),
4416:('HomeTeamTotal', 'Under', 1.5, 'ИТ1М (1.5)'),
4417:('HomeTeamTotal', 'Under', 2.0, 'ИТ1М (2)'),
4418:('HomeTeamTotal', 'Under', 2.5, 'ИТ1М (2.5)'),
4419:('HomeTeamTotal', 'Under', 3.0, 'ИТ1М (3)'),
4420:('HomeTeamTotal', 'Under', 3.5, 'ИТ1М (3.5)'),
4421:('HomeTeamTotal', 'Under', 4.0, 'ИТ1М (4)'),
4422:('HomeTeamTotal', 'Under', 4.5, 'ИТ1М (4.5)'),
4423:('HomeTeamTotal', 'Under', 5.0, 'ИТ1М (5)'),
4424:('HomeTeamTotal', 'Under', 5.5, 'ИТ1М (5.5)'),
4425:('HomeTeamTotal', 'Under', 6.0, 'ИТ1М (6)'),
4426:('HomeTeamTotal', 'Under', 6.5, 'ИТ1М (6.5)'),
8430:('DC', '12', None, '12'),
8433:('DC', '1X', None, '1X'),
8436:('DC', 'X2', None, 'X2'),
6112:('AwayTeamTotal', 'Over', 0.5, 'ИТ2Б (0.5)'),
6113:('AwayTeamTotal', 'Over', 1.0, 'ИТ2Б (1)'),
6114:('AwayTeamTotal', 'Over', 1.5, 'ИТ2Б (1.5)'),
6115:('AwayTeamTotal', 'Over', 2.0, 'ИТ2Б (2)'),
6116:('AwayTeamTotal', 'Over', 2.5, 'ИТ2Б (2.5)'),
6117:('AwayTeamTotal', 'Over', 3.0, 'ИТ2Б (3)'),
6118:('AwayTeamTotal', 'Over', 3.5, 'ИТ2Б (3.5)'),
6119:('AwayTeamTotal', 'Over', 4.0, 'ИТ2Б (4)'),
6120:('AwayTeamTotal', 'Over', 4.5, 'ИТ2Б (4.5)'),
6121:('AwayTeamTotal', 'Over', 5.0, 'ИТ2Б (5)'),
6122:('AwayTeamTotal', 'Over', 5.5, 'ИТ2Б (5.5)'),
6123:('AwayTeamTotal', 'Over', 6.0, 'ИТ2Б (6)'),
6124:('AwayTeamTotal', 'Over', 6.5, 'ИТ2Б (6.5)'),
6157:('AwayTeamTotal', 'Under', 0.5, 'ИТ2М (0.5)'),
6158:('AwayTeamTotal', 'Under', 1.0, 'ИТ2М (1)'),
6159:('AwayTeamTotal', 'Under', 1.5, 'ИТ2М (1.5)'),
6160:('AwayTeamTotal', 'Under', 2.0, 'ИТ2М (2)'),
6161:('AwayTeamTotal', 'Under', 2.5, 'ИТ2М (2.5)'),
6162:('AwayTeamTotal', 'Under', 3.0, 'ИТ2М (3)'),
6163:('AwayTeamTotal', 'Under', 3.5, 'ИТ2М (3.5)'),
6164:('AwayTeamTotal', 'Under', 4.0, 'ИТ2М (4)'),
6165:('AwayTeamTotal', 'Under', 4.5, 'ИТ2М (4.5)'),
6166:('AwayTeamTotal', 'Under', 5.0, 'ИТ2М (5)'),
6167:('AwayTeamTotal', 'Under', 5.5, 'ИТ2М (5.5)'),
6168:('AwayTeamTotal', 'Under', 6.0, 'ИТ2М (6)'),
6169:('AwayTeamTotal', 'Under', 6.5, 'ИТ2М (6.5)'),
}

def parse(item,now):
    m=item['matchInfo']
    tour=m['tournament']
    lid=IDS.get(tour['id'])
    if not lid and '2' in tour.get('mappings',{}).get('sstats',[]):lid=2
    if not lid:return
    state=m['status']
    odds={v['id']:v['value'] for v in item.get('currentOdds') or [] if v['id'] in MARKETS and 1<v.get('value',0)<=1000}
    score=[m.get('homeScore'),m.get('awayScore')]
    return dict(id=int(m['eventId']),l=lid,h=m['homeTeam']['name'],a=m['awayTeam']['name'],
        t=stamp(m['startDate']),s=state,score=score,sec=m.get('liveSeconds') or 0,
        updated=stamp(m['lastUpdate']) if m.get('lastUpdate') else 0,seen=int(now),o=odds)
def playable(x,t):
    if not week(t)<=x['t']<week(t)+604800:return False
    if x['s']=='Live':return t-x['seen']<20 and -5<=t-x['updated']<35 and None not in x['score'] and x['sec']<5400
    return x['s']=='NotStarted' and t+5<x['t'] and t-x['seen']<900
class Feed:
    def __init__(self):
        self.events={}
        self.regular={}
        self.result_due={}
        self.calls=deque()
        self.until=self.active=self.last=0
        self.error=''
        self.quota={}
        self.account='ожидание'
        self.session=None
    def touch(self):self.active=time.time()+180
    async def get(self,path,**params):
        now=time.time()
        while self.calls and self.calls[0]<=now-60:self.calls.popleft()
        if not KEY or now<self.until or len(self.calls)>=90:return
        self.calls.append(now)
        try:
            async with self.session.get('https://api.sstats.net/'+path,params=dict(params,apikey=KEY),allow_redirects=False) as r:
                if r.status!=200:
                    self.error='HTTP '+str(r.status)
                    if r.status==429:self.until=now+max(60,int(r.headers.get('Retry-After','60')) if r.headers.get('Retry-After','60').isdigit() else 60)
                    if r.status in (401,403):self.until=now+300
                    return
                body=await r.json(content_type=None)
                if body.get('status','OK')!='OK' or body.get('data') is None:
                    self.error='нет данных API'
                    return
                if path=='Account/Info':
                    for d in (r.headers,body['data']):
                        if hasattr(d,'items'):
                            for k,v in d.items():
                                if re.fullmatch(r'[\w-]{1,48}',k) and re.search('limit|remaining|requests|quota',k,re.I) and str(v).isdigit():self.quota[k]=int(v)
                    self.account='подключён'
                    return True
                self.last=int(time.time())
                self.error=''
                return body['data']
        except Exception as e:self.error=type(e).__name__
    def update(self,items,start):
        for item in items or []:
            try:x=parse(item,start)
            except (TypeError,KeyError,ValueError):continue
            if x and self.events.get(x['id'],{}).get('seen',0)<=start:self.events[x['id']]=x
    async def one(self,i):
        start=time.time()
        data=await self.get('pari/match/'+str(i))
        if data:
            try:x=parse(data,start)
            except (TypeError,KeyError,ValueError):return None
            if x and x["id"]==i:
                self.update([data],start)
                return self.events.get(i)
    async def confirm(self,x):
        day=datetime.fromtimestamp(x['t'],MSK).date().isoformat()
        if self.result_due.get(day,0)>time.time():return
        self.result_due[day]=time.time()+180
        games=await self.get('games/list',date=day)
        for g in games or []:
            event=(g.get('mappings') or {}).get('pari')
            ft=[g.get('homeFTResult'),g.get('awayFTResult')]
            if str(event).isdigit() and int(event) in self.events and None not in ft and (g.get('statusName','').startswith('Finished') or (g.get('elapsed') or 0)>=90):
                self.regular[int(event)]=ft
    def line(self):
        now=time.time()
        return [dict(x,o=x['o'] if playable(x,now) else {}) for x in sorted(list(self.events.values()),key=lambda x:(x['s']!='Live',x['t'])) if x['s'] in ('Live','NotStarted') and now-14400<x['t']<now+7*86400]
    def status(self):
        if not KEY:return 'SSTATS_API_KEY не задан'
        return 'SStats · '+self.account+' · '+('данные '+str(max(0,int(time.time()-self.last)))+' с назад' if self.last else 'загрузка')+('\n'+self.error if self.error else '')+('\nПауза API' if time.time()<self.until else '')
    async def run(self,connect):
        due={};live=account=0;checks={}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=9)) as self.session:
            while True:
                try:
                    now=time.time()
                    with closing(connect()) as db,db:
                        pending=settle(db,int(now))
                    active=self.active>now
                    if KEY and now>=self.until:
                        if now>=account:
                            account=now+3600
                            if not await self.get('Account/Info'):self.account='профиль недоступен'
                        if active and now>=live:
                            live=now+8
                            batch=await self.get('pari/matches',live='true',includeOdds='true',limit=500)
                            if batch is not None:
                                self.update(batch,now)
                                for x in self.events.values():
                                    if x['s']=='Live' and x['seen']<int(now):x['o']={}
                        for i in pending:
                            x=self.events.get(i)
                            if x and x['l']==2 and x['s']=='Finished' and i not in self.regular:
                                await self.confirm(x)
                        todo=[i for i,t in pending.items() if now>=t and now>=checks.get(i,0) and now-self.events.get(i,{}).get('seen',0)>20]
                        if todo:
                            i=min(todo,key=lambda i:checks.get(i,0))
                            checks[i]=now+40
                            await self.one(i)
                        if active:
                            i=min(IDS,key=lambda i:due.get(i,0))
                            if due.get(i,0)<=now:
                                batch=await self.get('pari/matches',leagueId=i,includeOdds='true',limit=150)
                                self.update(batch,now)
                                due[i]=now+(360 if i in list(IDS)[:7] else 2400) if batch is not None else now+90
                    self.events={i:x for i,x in self.events.items() if x['t']>now-86400 or i in pending}
                    checks={i:t for i,t in checks.items() if i in pending}
                except Exception as e:self.error=type(e).__name__
                await asyncio.sleep(1 if KEY else 10)
feed=Feed()
def grade(mid,a,b):
    g,n,p,_=MARKETS[mid]
    if g in ('1X2','DC'):return int(('1' if a>b else '2' if a<b else 'X') in n)*2-1
    if g=='BTS':return 1 if (min(a,b)>0)==(n=='Yes') else -1
    if g=='Handicap':v=(a-b if n=='Home' else b-a)+p
    else:v=({'Total':a+b,'HomeTeamTotal':a,'AwayTeamTotal':b}[g]-p)*(1 if n=='Over' else -1)
    return (v>0)-(v<0)
from decimal import Decimal,ROUND_HALF_UP
def payout(stake,k,legs):
    combos=list(itertools.combinations(legs,k))
    part,extra=divmod(stake,len(combos))
    total=Decimal(0)
    for i,combo in enumerate(combos):
        factor=math.prod(Decimal(str(x['price'])) if x['r']==1 else 0 if x['r']==-1 else 1 for x in combo)
        total+=factor*(part+(i<extra))
    return int(total.quantize(Decimal(1),rounding=ROUND_HALF_UP))
def money(n):return f'{n:,}'.replace(',',' ')+' ₽'
def balance(db,c,u,w):
    return SEED+db.execute('SELECT COALESCE(SUM(COALESCE(pay,0)-stake),0) FROM sp_slip WHERE c=? AND u=? AND w=?',(c,u,w)).fetchone()[0]
def board(db,c,w):
    sql='''SELECT p.u,p.n,count(b.id),coalesce(sum(b.pay>b.stake),0),coalesce(sum(case when b.pay is not null then b.pay-b.stake else 0 end),0),coalesce(sum(case when b.pay is null then b.stake else 0 end),0)
    FROM sp_people p LEFT JOIN sp_slip b ON b.c=p.c AND b.u=p.u AND (?=0 OR b.w=?) WHERE p.c=? GROUP BY p.u ORDER BY 5 DESC,4 DESC,p.n'''
    rows=[]
    for u,n,count,wins,profit,held in db.execute(sql,(w,w,c)):
        rank='Легенда' if profit>=100000 else 'Стратег' if profit>=25000 else 'Аналитик' if profit>0 else 'Дебютант' if not count else 'В игре' if profit==0 else 'На камбэке'
        rows.append(dict(u=u,n=n,count=count,wins=wins,profit=profit,held=held,rank=rank))
    return rows
def table(db,c,w):
    return '\n'.join(f"{i}. {r['n']} · {money(r['profit'])} · {r['rank']}" for i,r in enumerate(board(db,c,w),1))[:3400]
def notify(db,c,text):
    db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'sport',key,? FROM rooms WHERE chat=?",(text,c))
def settle(db,t):
    pending={}
    for id,c,u,w,k,s,raw in db.execute('SELECT id,c,u,w,k,stake,legs FROM sp_slip WHERE pay IS NULL').fetchall():
        legs=json.loads(raw)
        for leg in legs:
            if 'r' in leg:continue
            i=leg['id'];x=feed.events.get(i)
            if x and x['s']=='Finished' and (i in feed.regular or (x['l']!=2 and None not in x['score'] and x['sec']<=6000)):
                leg['result']=feed.regular.get(i,x['score'])
                leg['r']=grade(leg['mid'],*leg['result'])
            elif (x and x['s'] in ('Cancelled','Canceled','Postponed','Abandoned')) or t>=leg['t']+172800:
                leg['r']=0
            else:pending[i]=leg['t']
        new=json.dumps(legs,ensure_ascii=False)
        if all('r' in l for l in legs):
            pay=payout(s,k,legs)
            if db.execute('UPDATE sp_slip SET legs=?,pay=?,done=? WHERE id=? AND pay IS NULL',(new,pay,t,id)).rowcount and pay>s:
                name=db.execute('SELECT n FROM sp_people WHERE c=? AND u=?',(c,u)).fetchone()[0]
                notify(db,c,f'⚽ {name} · купон №{id}\nВыплата {money(pay)} · прибыль +{money(pay-s)}')
        elif new!=raw:db.execute('UPDATE sp_slip SET legs=? WHERE id=?',(new,id))
    for c,w in db.execute('SELECT DISTINCT c,w FROM sp_slip WHERE w<? AND NOT EXISTS (SELECT 1 FROM sp_sent z WHERE z.c=sp_slip.c AND z.w=sp_slip.w)',(week(t),)).fetchall():
        if not db.execute('SELECT 1 FROM sp_slip WHERE c=? AND w=? AND pay IS NULL',(c,w)).fetchone():
            if db.execute('INSERT OR IGNORE INTO sp_sent VALUES(?,?)',(c,w)).rowcount:
                notify(db,c,'🏆 P28 Sport · неделя с '+datetime.fromtimestamp(w,MSK).strftime('%d.%m')+'\nЧистый результат\n'+table(db,c,w))
    return pending

def member(db,c,u,n):
    db.execute('INSERT INTO sp_people VALUES(?,?,?) ON CONFLICT(c,u) DO UPDATE SET n=excluded.n WHERE n<>excluded.n',(c,u,' '.join(n.split())[:32]))
def slips(db,c,u,w,mode):
    clause={'mine':'AND u=?','friends':'AND u<>?','archive':'AND u=? AND w<?'}[mode]
    if mode!='archive':clause+=' AND w=?'
    rows=db.execute('SELECT id,u,t,k,stake,legs,pay,done FROM sp_slip WHERE c=? '+clause+' ORDER BY id DESC LIMIT 80',(c,u,w))
    return [dict(id=i,u=v,t=t,k=k,stake=s,legs=json.loads(raw),pay=p,done=d) for i,v,t,k,s,raw,p,d in rows]
def command(db,c,u,n,cmd):
    feed.touch()
    w=week(time.time())
    if cmd=='sportstatus':
        return '⚙ P28 Sport\n'+feed.status()+f'\nЗапросов за минуту · {len([t for t in list(feed.calls) if t>time.time()-60])} из 90 по настройке бота\n'+('\n'.join(f'{k} · {v}' for k,v in feed.quota.copy().items()) or 'Квота сервиса не указана')+'\n'+' · '.join(f"{n} {sum(x['l']==l for x in feed.line())}" for l,n in L.items())
    member(db,c,u,n)
    header='⚽ P28 SPORT · виртуальные ₽\n'
    if cmd in ('sporttop','sportall'):return header+('За всё время' if cmd=='sportall' else 'За неделю')+' · прибыль\n'+table(db,c,0 if cmd=='sportall' else w)
    if cmd in ('bets','sporthistory'):
        rows=slips(db,c,u,w,'archive' if cmd=='sporthistory' else 'mine')
        return header+('\n'.join(f"№{x['id']} · {money(x['stake'])} → "+('в игре' if x['pay']==None else money(x['pay'])) for x in rows[:12]) or 'Купонов пока нет')
    if cmd in ('matches','live'):
        line=[x for x in feed.line() if (x['s']=='Live')==(cmd=='live')]
        return header+('\n'.join((datetime.fromtimestamp(x['t'],MSK).strftime('%d.%m %H:%M') if cmd=='matches' else ':'.join(map(str,x['score'])))+f" · {x['h']} — {x['a']}" for x in line[:12]) or 'Сейчас в списке нет матчей. '+feed.status())
    r=next(x for x in board(db,c,w) if x['u']==u)
    return header+f"{r['n']} · {r['rank']}\nДоступно {money(balance(db,c,u,w))} · в игре {money(r['held'])}\nКупонов {r['count']} · прибыль {money(r['profit'])}\nКаждый понедельник в 00:00 МСК новый баланс 100 000 ₽.\n/live · /matches · /bets · /sporttop · /sportall"
class Reject(Exception):pass
def check(ok,msg='Проверь купон'):
    if not ok:raise Reject(msg)
def existing(db,c,u,b):
    return db.execute('SELECT id FROM sp_slip WHERE c=? AND u=? AND nonce=?',(c,u,b['nonce'])).fetchone()
async def place(connect,c,u,b):
    picks=b['picks'];k=b['k'];s=b['stake']
    check(re.fullmatch('[a-zA-Z0-9-]{12,64}',b['nonce']))
    check(type(s)==int and 100<=s<=10000000 and type(picks)==list and 1<=len(picks)<=6 and type(k)==int and 1<=k<=len(picks))
    check(k>=2 or len(picks)==1)
    ids=[p['id'] for p in picks]
    check(all(type(i)==int and i in feed.events for i in ids) and len(ids)==len(set(ids)))
    now=time.time();w=week(now)
    with closing(connect()) as db:
        old=existing(db,c,u,b)
        if old:return old[0]
        check(s<=balance(db,c,u,w),'Недостаточно виртуальных ₽')
        check(not db.execute('SELECT 1 FROM sp_slip WHERE c=? AND u=? AND t>?',(c,u,now-3)).fetchone(),'Подожди 3 секунды')
    check(all(playable(feed.events[i],now) for i in ids),'Приём приостановлен. Обнови линию')
    if any(feed.events[i]['s']=='Live' for i in ids):await asyncio.sleep(3)
    fresh=await asyncio.gather(*(feed.one(i) for i in ids))
    t=int(time.time())
    check(week(t)==w,'Началась новая неделя')
    legs=[]
    for p,x in zip(picks,fresh):
        check(x and playable(x,t) and feed.events.get(p['id'],{}).get('o',{}).get(p['mid'])==p['price'] and feed.events[p['id']]['score']==x['score'] and feed.events[p['id']]['s']==x['s'],'Нет свежего подтверждения от SStats')
        mid=p['mid']
        check(type(mid)==int and mid in x['o'] and x['o'][mid]==p['price'] and x['score']==p['score'] and x['s']==p['s'] and x['t']==p['t'],'Линия изменилась. Выбери исход заново')
        legs.append(dict(id=x['id'],t=x['t'],title=x['h']+' — '+x['a'],mid=mid,label=MARKETS[mid][3],price=x['o'][mid],live=x['s']=='Live'))
    check(payout(s,k,[dict(l,r=1) for l in legs])<=10**12,'Слишком большой коэффициент')
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        old=existing(db,c,u,b)
        if old:return old[0]
        check(s<=balance(db,c,u,w),'Недостаточно виртуальных ₽')
        check(not db.execute('SELECT 1 FROM sp_slip WHERE c=? AND u=? AND t>?',(c,u,t-3)).fetchone(),'Подожди 3 секунды')
        return db.execute('INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs) VALUES(?,?,?,?,?,?,?,?)',(c,u,w,t,b['nonce'],k,s,json.dumps(legs,ensure_ascii=False))).lastrowid
def install(app,connect,auth):
    busy=set()
    async def api(request):
        try:
            b=await request.json()
            key,u,n,_=auth(b['auth'])
            with closing(connect()) as db,db:
                c=db.execute('SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()[0]
                member(db,c,u,n)
            feed.touch()
            receipt=None
            if 'picks' in b:
                check(u not in busy,'Купон уже проверяется')
                busy.add(u)
                try:receipt=await place(connect,c,u,b)
                finally:busy.discard(u)
            now=int(time.time());w=week(now)
            with closing(connect()) as db:
                out=dict(u=u,t=now,w=w,balance=balance(db,c,u,w),receipt=receipt,status=feed.status())
                if b.get('view')=='stats':
                    graph=[SEED]
                    for delta, in db.execute('SELECT pay-stake FROM sp_slip WHERE c=? AND u=? AND w=? AND pay IS NOT NULL ORDER BY done,id',(c,u,w)):graph.append(graph[-1]+delta)
                    out.update(rows=board(db,c,w),all=board(db,c,0),graph=graph[-200:],**{k:slips(db,c,u,w,k) for k in ('mine','friends','archive')})
                else:
                    line=feed.line()
                    out.update(line=line,leagues=L,markets={i:[MARKETS[i][0],MARKETS[i][3]] for x in line for i in x['o']})
            response=web.json_response(out,headers={'Cache-Control':'no-store'})
            response.enable_compression()
            return response
        except Reject as e:return web.json_response({'error':str(e)},status=409)
        except Exception as e:
            print('Sport',type(e).__name__,flush=True)
            return web.json_response({'error':'Открой раздел заново через /sport в группе'},status=400)
    async def worker(app):
        task=asyncio.create_task(feed.run(connect))
        yield
        task.cancel()
        with suppress(asyncio.CancelledError):await task
    app.cleanup_ctx.append(worker)
    app.router.add_post('/sport-api',api)
