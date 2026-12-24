"""P28 Sport. Club wallets and historic football results."""
import bank, arena
from sports_provider import RequestBudget, linked_game, score_pair, timestamp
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
L={2:'Лига чемпионов',39:'АПЛ',140:'Ла Лига',135:'Серия А',78:'Бундеслига',61:'Лига 1',235:'РПЛ',
   45:'Кубок Англии',48:'Кубок лиги Англии',143:'Кубок Испании',137:'Кубок Италии',81:'Кубок Германии',66:'Кубок Франции',237:'Кубок России'}
IDS={11918:39,11922:140,11924:135,11916:78,11920:61,11935:235,**dict.fromkeys([113724,119726,119727,38720,15290,15870,34195,16128,34507,141754],2)}
# National cups. Their Pari tournament ids are not fixed in advance: a tournament is recognised by its
# SStats league mapping or, failing that, by its name, and remembered in sp_cups. SSTATS_CUPS can pin
# ids by hand: "pariTournamentId:leagueId,..." (for example "12345:237").
CUPS={45:('fa cup','кубок англии'),48:('efl cup','carabao','кубок английской лиги','кубок лиги англии'),
      143:('copa del rey','кубок испании','кубок короля'),137:('coppa italia','кубок италии'),
      81:('dfb','кубок германии'),66:('coupe de france','кубок франции'),237:('russian cup','russia cup','кубок россии')}
NOT_CUP=('women','жен','frauen','femin','fémin','dames','u17','u18','u19','u20','u21','u23','до 1','до 2','youth','юнош','молод','junior','scot','шотл','wales','уэльс','irish','ирланд','super','супер')
# Knockout ties can go to extra time; bets settle on the 90-minute score, confirmed via games/list.
KNOCKOUT={2,*CUPS}
found={int(a):int(b) for a,b in re.findall(r'(\d+)\s*:\s*(\d+)',os.getenv('SSTATS_CUPS','')) if int(b) in CUPS}
fresh=set()
def cup_of(tour):
    mapped={int(v) for v in tour.get('mappings',{}).get('sstats',[]) if str(v).isdigit()}&set(CUPS)
    if mapped:return min(mapped)
    name=' '.join(str(tour.get(k) or '') for k in ('name','title','categoryName','countryName')).lower()
    if any(w in name for w in NOT_CUP):return None
    return next((l for l,words in CUPS.items() if any(w in name for w in words)),None)
def league_of(tour):
    i=tour['id']
    if i in IDS:return IDS[i]
    if i in found:return found[i]
    if '2' in tour.get('mappings',{}).get('sstats',[]):return 2
    l=cup_of(tour)
    if l:found[i]=l;fresh.add(i)
    return l
def week(t):
    d=datetime.fromtimestamp(t,MSK)
    return int((d-timedelta(days=d.weekday())).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
def stamp(s):
    ts=timestamp(s)
    if ts is None:raise ValueError('Missing match time')
    return ts
def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS sp_closed10(id INTEGER PRIMARY KEY,amount INTEGER);
    CREATE TABLE IF NOT EXISTS sp_edit10(chat INTEGER,i INTEGER,msg INTEGER,PRIMARY KEY(chat,i));
    CREATE TABLE IF NOT EXISTS sp_person10(c INTEGER,u TEXT,i INTEGER,gid INTEGER,expiry INTEGER,seen TEXT,kinds TEXT,PRIMARY KEY(c,u,i));
    CREATE TABLE IF NOT EXISTS sp_dm10(id INTEGER PRIMARY KEY,u TEXT,body TEXT);
    CREATE TABLE IF NOT EXISTS sp_watch(c INTEGER,i INTEGER,gid INTEGER,expiry INTEGER,seen TEXT,PRIMARY KEY(c,i));
    CREATE TABLE IF NOT EXISTS sp_people(c INTEGER,u TEXT,n TEXT,PRIMARY KEY(c,u));
    CREATE TABLE IF NOT EXISTS sp_slip(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,w INTEGER,t INTEGER,nonce TEXT,k INTEGER,stake INTEGER,legs TEXT,pay INTEGER,done INTEGER, UNIQUE(c,u,nonce));
    CREATE INDEX IF NOT EXISTS sp_week ON sp_slip(c,w,u);
    CREATE INDEX IF NOT EXISTS sp_open ON sp_slip(pay);
    CREATE TABLE IF NOT EXISTS sp_sent(c INTEGER,w INTEGER,PRIMARY KEY(c,w));
    CREATE TABLE IF NOT EXISTS sp_cups(tid INTEGER PRIMARY KEY,l INTEGER);
    """)
    arena.schema(db)
    for tid,l in db.execute('SELECT tid,l FROM sp_cups'):
        if l in CUPS:found.setdefault(tid,l)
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
    lid=league_of(tour)
    if not lid:return
    state=m['status']
    odds={v['id']:v['value'] for v in item.get('currentOdds') or [] if v['id'] in MARKETS and 1<v.get('value',0)<=1000}
    if not str((m.get('mappings') or {}).get('sstats')).isdigit() or lid in KNOCKOUT:
        odds={i:v for i,v in odds.items() if MARKETS[i][0] not in ('Yellow','Corners')}
    if m.get('isSuspended') or m.get('isBlocked') or m.get('isVar'):odds={}
    if state=='Live' and (m.get('liveSeconds') or 0)>=2700:
        odds={i:v for i,v in odds.items() if not MARKETS[i][0].startswith('First')}
    if m.get('isDeleted'):odds={}
    score=[m.get('homeScore'),m.get('awayScore')]
    gid=(m.get('mappings') or {}).get('sstats')
    return dict(gid=int(gid) if str(gid).isdigit() else None,id=int(m['eventId']),l=lid,h=m['homeTeam']['name'],a=m['awayTeam']['name'],
        t=stamp(m['startDate']),s=state,ht=[m.get('homeScoreHT'),m.get('awayScoreHT')],score=score,sec=m.get('liveSeconds') or 0,
        suspended=bool(m.get('isSuspended') or m.get('isBlocked') or m.get('isVar')),updated=stamp(m['lastUpdate']) if m.get('lastUpdate') else 0,seen=int(now),o=odds)
def playable(x,t):
    if x.get('suspended') or not week(t)<=x['t']<week(t)+604800:return False
    if x['s']=='Live':return x['t']<=t and 0<=t-x['seen']<20 and -5<=t-x['updated']<35 and score_pair(x['score']) and x['sec']<5400
    return x['s']=='NotStarted' and t+5<x['t'] and t-x['seen']<900
class Feed:
    def __init__(self):
        self.events={}
        self.regular={}
        self.result_due={}
        limit=os.getenv('SSTATS_RPM','90')
        daily=os.getenv('SSTATS_RPD','')
        self.budget=RequestBudget(min(90,max(1,int(limit))) if limit.isdigit() else 90,daily=int(daily) if daily.isdigit() and int(daily)>0 else None)
        self.calls=self.budget.calls
        self.active=self.last=0
        self.last_line=0
        self.error=''
        self.quota={}
        self.account='ожидание'
        self.session=None
    @property
    def until(self):return self.budget.until
    def touch(self):self.active=time.time()+180
    async def get(self,path,urgent=False,**params):
        now=time.time()
        if not KEY or not self.budget.allow(now,urgent):return
        # All paths, including detail endpoints and urgent confirmation, share one budget.
        try:
            async with self.session.get('https://api.sstats.net/'+path,params=dict(params,apikey=KEY),allow_redirects=False) as r:
                self.budget.observe(r.status,r.headers,now)
                if r.status!=200:
                    self.error='HTTP '+str(r.status)
                    return
                body=await r.json(content_type=None)
                if body.get('status','OK')!='OK' or body.get('data') is None:
                    self.error='нет данных API';self.budget.unavailable(now)
                    return
                if path=='Account/Info':
                    for d in (r.headers,body['data']):
                        if hasattr(d,'items'):
                            for k,v in d.items():
                                if re.fullmatch(r'[\w-]{1,48}',k) and re.search('limit|remaining|requests|quota',k,re.I) and str(v).isdigit():self.quota[k]=int(v)
                    self.account='подключён'
                    return True
                self.last=int(time.time())
                if path=='pari/matches':self.last_line=self.last
                self.error=''
                return body['data']
        except Exception as e:
            self.error=type(e).__name__;self.budget.unavailable(time.time())
    def update(self,items,start):
        for item in items or []:
            try:x=parse(item,start)
            except (TypeError,KeyError,ValueError):continue
            if x and self.events.get(x['id'],{}).get('seen',0)<=start:
                i=x['id'];old=self.events.get(i,{})
                if old and (old['t']!=x['t'] or (old.get('gid') and x.get('gid') and old['gid']!=x['gid'])):
                    self.regular.pop(i,None);details10.pop(i,None);ticks9.pop(i,None)
                if old.get('t')==x['t']:x['gid']=x['gid'] or old.get('gid')
                self.events[i]=x
                prices=[x['o'].get(n) for n in (8250,8256,8253)]
                ticks=ticks9.setdefault(i,deque(maxlen=50))
                if any(prices) and (not ticks or ticks[-1][1]!=prices):ticks.append([int(start),prices])
    async def one(self,i,urgent=False):
        start=time.time()
        data=await self.get('pari/match/'+str(i),urgent)
        if data:
            try:x=parse(data,start)
            except (TypeError,KeyError,ValueError):return None
            if x and x["id"]==i:
                self.update([data],start)
                return self.events.get(i)
    async def confirm(self,x):
        await self.confirm_list(x)
        gid=x.get('gid')
        if not gid or x['id'] in self.regular:return
        key=('game',gid)
        if self.result_due.get(key,0)>time.time():return
        self.result_due[key]=time.time()+120
        data=await self.get('games/'+str(gid))
        g=(data or {}).get('game') or {}
        if str(g.get('id'))==str(gid):self.accept_ft(x['id'],g)

    def accept_ft(self,i,g):
        ft=[g.get('homeFTResult'),g.get('awayFTResult')]
        event=self.events.get(i)
        if event and linked_game(event,g) and str(g.get('statusName')).startswith('Finished') and score_pair(ft):
            self.regular[i]=ft
            if not event.get('gid'):event['gid']=int(g['id'])
            return True
        return False

    async def confirm_list(self,x):
        # Date-based endpoint may group fixtures by UTC or local date.
        days=dict.fromkeys(datetime.fromtimestamp(x['t'],zone).date().isoformat() for zone in (timezone.utc,MSK))
        for day in days:
            if x['id'] in self.regular:return
            if self.result_due.get(day,0)>time.time():continue
            self.result_due[day]=time.time()+180
            games=await self.get('games/list',date=day)
            for g in games or []:
                event=(g.get('mappings') or {}).get('pari')
                for value in (event if isinstance(event,list) else [event]):
                    if str(value).isdigit():self.accept_ft(int(value),g)
                if x.get('gid') and str(g.get('id'))==str(x['gid']):self.accept_ft(x['id'],g)
    def line(self):
        now=time.time()
        return [dict(x,o=x['o'] if playable(x,now) else {}) for x in sorted(list(self.events.values()),key=lambda x:(x['s']!='Live',x['t'])) if x['s'] in ('Live','NotStarted') and now-14400<x['t']<now+7*86400]
    def status(self):
        if not KEY:return 'SSTATS_API_KEY не задан'
        cups='\nКубки · '+' · '.join(n+(' ✓' if l in found.values() else ' —') for l,n in L.items() if l in CUPS)
        return 'SStats · '+self.account+' · '+('линия '+str(max(0,int(time.time()-self.last_line)))+' с назад' if self.last_line else 'линия загружается')+('\n'+self.error if self.error else '')+('\nПауза API' if time.time()<self.until else '')+cups
    async def run(self,connect):
        due={};live=account=sweep11=scan=0;checks={}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=9)) as self.session:
            while True:
                try:
                    now=time.time()
                    with closing(connect()) as db,db:
                        db.execute('BEGIN IMMEDIATE')
                        for tid in list(fresh):
                            db.execute('INSERT OR REPLACE INTO sp_cups VALUES(?,?)',(tid,found[tid]));fresh.discard(tid)
                        pending=settle(db,int(now))
                    # Tournament errors should never roll back a wallet settlement.
                    with closing(connect()) as db,db:
                        arena.resolve(db,int(now),pending)
                    with closing(connect()) as db,db:
                        if not hasattr(self,'reported_slips'):self.reported_slips={};self.audit_due=0
                        if now>=self.audit_due and now<1797863400:
                            self.audit_due=now+60
                            for raw,pay in db.execute("SELECT legs,pay FROM sp_slip WHERE id=49 AND legs LIKE '%Le Havre%'"):
                                results=[l.get('r') for l in json.loads(raw)]
                                if getattr(self,'last49',None)!=(results,pay):
                                    print('SlipResult 49',results,pay,flush=True)
                                    self.last49=(results,pay)
                            for sid,raw,pay in db.execute('SELECT id,legs,pay FROM sp_slip WHERE t>=? AND t<? AND legs LIKE ?', (1797690600-604800,1797698700,'%Thaon%')):
                                parts=json.loads(raw)
                                for part in parts:
                                    if verified_leg(part):
                                        state=(part.get('r'),sum('r' in l for l in parts),len(parts),pay)
                                        if self.reported_slips.get(sid)!=state:
                                            print('SportCheck',sid,*state,flush=True)
                                            self.reported_slips[sid]=state
                        if now>=sweep11:
                            bank.settle(db,int(now))
                            sweep11=now+45
                        need_stats={l['id'] for raw, in db.execute('SELECT legs FROM sp_slip WHERE pay IS NULL') for l in json.loads(raw) if 'r' not in l and MARKETS[l['mid']][0] in ('Corners','Yellow')}
                        for i in list(details10):
                            if i not in need_stats:details10.pop(i,None)
                    active=self.active>now or any(t<=now<t+14400 for t in pending.values())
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
                            if i in feed.events and feed.events[i]['s']=='Finished' and (i not in details10 or len(details10[i])<3):
                                if i in need_stats:await stats10(feed.events[i])
                            x=self.events.get(i)
                            if x and x['s']=='Finished' and i not in self.regular and (x['l'] in KNOCKOUT or not score_pair(x['score']) or x['sec']>6000):
                                await self.confirm(x)
                        todo=[i for i,t in pending.items() if now>=t and now>=checks.get(i,0) and now-self.events.get(i,{}).get('seen',0)>20]
                        if todo:
                            i=min(todo,key=lambda i:checks.get(i,0))
                            checks[i]=now+40
                            await self.one(i)
                        if active and now>=scan:
                            # Without a league filter the line lists every tournament; only names and mappings are read here.
                            scan=now+1800
                            for item in await self.get('pari/matches',limit=500) or []:
                                with suppress(TypeError,KeyError,ValueError,AttributeError):league_of(item['matchInfo']['tournament'])
                        if active:
                            tours={**IDS,**found}
                            i=min(tours,key=lambda i:due.get(i,0))
                            if due.get(i,0)<=now:
                                batch=await self.get('pari/matches',leagueId=i,includeOdds='true',limit=150)
                                self.update(batch,now)
                                due[i]=now+(360 if i in list(IDS)[:7] else 900 if i in found else 2400) if batch is not None else now+90
                    self.events={i:x for i,x in self.events.items() if x['t']>now-86400 or i in pending}
                    for i in list(ticks9):
                        if i not in self.events:ticks9.pop(i,None)
                    checks={i:t for i,t in checks.items() if i in pending}
                    self.regular={i:v for i,v in self.regular.items() if i in self.events}
                    self.result_due={k:t for k,t in self.result_due.items() if t>now-3600}
                except Exception as e:self.error=type(e).__name__
                await asyncio.sleep(1 if KEY else 10)
feed=Feed()
def grade(mid,a,b,*rest):
    g,n,p,_=MARKETS[mid]
    if g=='HTFT':
        outcome=lambda a,b:'Home' if a>b else 'Away' if b>a else 'Draw'
        return 1 if outcome(a,b)+'/'+outcome(*rest)==n else -1
    if g in ('Corners','Yellow','FirstTotal','SecondTotal'):g='Total'
    if g in ('First1X2','Second1X2'):g='1X2'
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
    return bank.balance(db,c,u,w)
def board(db,c,w):
    sql='''SELECT p.u,p.n,count(b.id),coalesce(sum(b.pay>b.stake),0),coalesce(sum(case when b.pay is not null then b.pay-b.stake else 0 end),0),coalesce(sum(case when b.pay is null then b.stake else 0 end),0)
    FROM sp_people p LEFT JOIN sp_slip b ON b.c=p.c AND b.u=p.u AND ((?=0 AND b.w>0) OR b.w=?) WHERE p.c=? GROUP BY p.u ORDER BY 5 DESC,4 DESC,p.n'''
    rows=[]
    wallet=bank.economy.started(db,c)
    fees=dict(db.execute("SELECT u,sum(max(0,pay-stake)*?/100) FROM sp_slip WHERE c=? AND (w=? OR ?=0) AND pay IS NOT NULL GROUP BY u",
                         (bank.SPORT_FEE,c,w,w))) if wallet else {}
    for u,n,count,wins,profit,held in db.execute(sql,(w,w,c)):
        profit-=fees.get(u,0)
        rank='Легенда' if profit>=100000 else 'Стратег' if profit>=25000 else 'Аналитик' if profit>0 else 'Дебютант' if not count else 'В игре' if profit==0 else 'На камбэке'
        rows.append(dict(u=u,n=n,count=count,wins=wins,profit=profit,held=held,rank=rank))
    if wallet:
        rows.sort(key=lambda r:(-r['profit'],-r['wins'],r['n']))
    return rows
def table(db,c,w):
    return '\n'.join(f"{i}. {r['n']} · {money(r['profit'])} · {r['rank']}" for i,r in enumerate(board(db,c,w),1))[:3400]
def notify(db,c,text,result=False):
    # Payouts and weekly results respect the group's switch; live match updates were asked for explicitly.
    if result and db.execute("SELECT 1 FROM club_quiet WHERE chat=? AND game='sport'",(c,)).fetchone():return
    db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'sport',key,? FROM rooms WHERE chat=?",(text,c))
# Verified result for missing provider mapping, 19 Dec 2026 14:30 UTC.
# https://pacysports.com/football/match/es-thaon-vs-us-quevilly-2dj6aa1ffq
def verified_leg(leg):
    return (leg.get('league')=='Кубок Франции' and leg.get('title')=='Thaon — Quevilly'
            and leg['t']==1797690600 and leg['mid']==8253)

# Coupe de France, 19 Dec 2026 17:00 UTC. Match report supplied
# by the operator (bookmaker-ratings.ru), goals at 60, 61 and 89.
def racing_ft(leg, event, now):
    return (leg.get('league')=='Кубок Франции' and leg.get('title')=='Racing Paris — Le Havre'
            and leg['t']==1797699600 and leg['mid'] in (8250,8253,8256)
            and now>=1797707700 and event and event['t']==leg['t']
            and event['s']=='Finished' and event['score']==[1,2])

def same_fixture(leg,event):
    if not event or event.get('id',leg['id'])!=leg['id'] or event.get('t')!=leg.get('t'):
        return False
    if leg.get('gid') and event.get('gid') and leg['gid']!=event['gid']:
        return False
    if leg.get('league') and event.get('l') in L and L[event['l']]!=leg['league']:
        return False
    return not (event.get('h') and event.get('a') and leg.get('title') and leg['title']!=event['h']+' — '+event['a'])


def settle(db,t):
    pending={}
    for id,c,u,w,k,s,raw in db.execute('SELECT id,c,u,w,k,stake,legs FROM sp_slip WHERE pay IS NULL').fetchall():
        legs=json.loads(raw)
        for leg in legs:
            if 'r' in leg:continue
            i=leg['id'];x=feed.events.get(i)
            if t<leg['t']:
                pending[i]=leg['t']
                continue
            if x and not same_fixture(leg,x):
                if t>=leg['t']+172800:leg.update(r=0,resolution='rescheduled')
                else:pending[i]=leg['t']
                continue
            if i not in feed.regular and racing_ft(leg,x,t):
                leg.update(result=[1,2],basis=[1,2],r=grade(leg['mid'],1,2),resolution='verified')
                continue
            if verified_leg(leg) and t>=1797698700 and i not in feed.regular and (not x or (x['t']==leg['t'] and x['score']==[2,1] and x['s']=='Finished')):
                leg.update(result=[2,1],basis=[2,1],r=grade(leg['mid'],2,1),resolution='verified')
                continue
            if x and x['t']==leg['t'] and x['s']=='Finished' and (i in feed.regular or (x['l'] not in KNOCKOUT and score_pair(x['score']) and x['sec']<=6000)):
                score=feed.regular.get(i,x['score'])
                selected=legscore(leg,x,score,True)
                if selected is not None:
                    leg['result']=score;leg['basis']=selected;leg['r']=grade(leg['mid'],*selected);leg['resolution']='confirmed90' if i in feed.regular else 'finished'
                elif t>=leg['t']+172800:leg.update(r=0,resolution='missing_stats')
                else:pending[i]=leg['t']
            elif x and x['t']==leg['t'] and x['s'] in ('Cancelled','Canceled','Postponed','Abandoned'):
                leg.update(r=0,resolution='cancelled')
            elif t>=leg['t']+172800:
                leg.update(r=0,resolution='no_result')
            else:pending[i]=leg['t']
        store(db,id,c,u,w,k,s,legs,raw,t)
    for c,w in db.execute('SELECT DISTINCT c,w FROM sp_slip WHERE w>0 AND w<? AND NOT EXISTS (SELECT 1 FROM sp_sent z WHERE z.c=sp_slip.c AND z.w=sp_slip.w)',(week(t),)).fetchall():
        if not db.execute('SELECT 1 FROM sp_slip WHERE c=? AND w=? AND pay IS NULL',(c,w)).fetchone():
            if db.execute('INSERT OR IGNORE INTO sp_sent VALUES(?,?)',(c,w)).rowcount:
                notify(db,c,'🏆 P28 Sport · неделя с '+datetime.fromtimestamp(w,MSK).strftime('%d.%m')+'\nЧистый результат\n'+table(db,c,w)+'\n'+'\n'.join(awards10(db,c,w)),True)
    return pending

def store(db,id,c,u,w,k,s,legs,raw,t):
    """Save a slip's legs; once every leg has a result, pay it out. Returns the payout, or None while legs are open."""
    new=json.dumps(legs,ensure_ascii=False)
    if not all('r' in l for l in legs):
        if new!=raw:db.execute('UPDATE sp_slip SET legs=? WHERE id=? AND pay IS NULL',(new,id))
        return None
    pay=payout(s,k,legs)
    changed=db.execute('UPDATE sp_slip SET legs=?,pay=?,done=? WHERE id=? AND pay IS NULL',(new,pay,t,id)).rowcount
    if changed:bank.refund(db,id,pay,t)
    if changed and pay>s:
        net=pay-((pay-s)*bank.SPORT_FEE//100 if bank.economy.started(db,c) else 0)
        name=(db.execute('SELECT n FROM sp_people WHERE c=? AND u=?',(c,u)).fetchone() or ['Игрок'])[0]
        if any(l.get('dm10') for l in legs):db.execute('INSERT INTO sp_dm10(u,body) VALUES(?,?)',(u,'Купон №'+str(id)+' выиграл · '+money(net)))
        game_type='Свободный · ' if w<0 else ''
        notify(db,c,f'⚽ {game_type}{name} · купон №{id}\nВыплата {money(net)} · прибыль +{money(net-s)}',True)
    return pay if changed else None

def member(db,c,u,n):
    db.execute('INSERT INTO sp_people VALUES(?,?,?) ON CONFLICT(c,u) DO UPDATE SET n=excluded.n WHERE n<>excluded.n',(c,u,' '.join(n.split())[:32]))
def slips(db,c,u,w,mode):
    clause={'mine':'AND u=?','friends':'AND u<>?','archive':'AND u=? AND w<?'}[mode]
    if mode!='archive':clause+=' AND w=?'
    else:clause+=' AND w>0'
    rows=db.execute('SELECT id,u,t,k,stake,legs,pay,done FROM sp_slip WHERE c=? '+clause+' ORDER BY id DESC LIMIT 80',(c,u,w))
    result=[]
    for i,v,t,k,s,raw,p,d in rows:
        legs=[read10(l,time.time()) for l in json.loads(raw)]
        out=dict(id=i,u=v,t=t,k=k,stake=s,legs=legs,pay=p,done=d)
        out['closed']=bool(db.execute('SELECT 1 FROM sp_closed10 WHERE id=?',(i,)).fetchone()) if p is not None else False
        part=db.execute('SELECT parent,child,percent FROM sp_part WHERE parent=? OR child=?',(i,i)).fetchone()
        if part:
            out.update(parent=part[0],child=part[1],percent=part[2])
        if p is not None and bank.economy.started(db,c):out['netPay']=p-max(0,p-s)*bank.SPORT_FEE//100
        out['own']=bank.first(db,'SELECT own FROM fund12 WHERE id=?',i)
        if p is None:
            out['possible']=payout(s,k,[dict(l,r=l.get('r',1)) for l in legs])
            out['projection']=estimate10(s,k,legs)
            if mode=='mine':
                out['offer']=quote10(s,k,legs,time.time())
                if out['offer'] and not part:
                    out['quotes']={pct:quote10(s*pct//100,k,legs,time.time()) for pct in (25,50,75)}
        for leg in legs:
            leg.pop('dm10',None)
            if out['closed']:
                for key in ('current','hint','project','minute','status'):leg.pop(key,None)
        result.append(out)
    return result
def command(db,c,u,n,cmd):
    feed.touch()
    w=week(time.time())
    if cmd=='sportstatus':
        return '⚙ P28 Sport\n'+feed.status()+f'\nЗапросов за минуту · {len([t for t in list(feed.calls) if t>time.time()-60])} из {feed.budget.total} по настройке бота\n'+('\n'.join(f'{k} · {v}' for k,v in feed.quota.copy().items()) or 'Квота сервиса не указана')+'\n'+' · '.join(f"{n} {sum(x['l']==l for x in feed.line())}" for l,n in L.items())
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
    funds='Только кошелёк /bank' if bank.economy.started(db,c) else f'Фрибет недели · {money(bank.base(db,c,u,w))}. Кошелёк /bank'
    return header+f"{r['n']} · {r['rank']}\nБаланс · {money(balance(db,c,u,w))} · в игре {money(r['held'])}\nКупонов {r['count']} · прибыль {money(r['profit'])}\n{funds}\n/live · /matches · /bets · /sporttop · /sportall"
class Reject(Exception):
    def __init__(self,msg,**extra):
        super().__init__(msg);self.extra=extra
def check(ok,msg='Проверь купон'):
    if not ok:raise Reject(msg)
def existing(db,c,u,b):
    return db.execute('SELECT id FROM sp_slip WHERE c=? AND u=? AND nonce=?',(c,u,b['nonce'])).fetchone()
def scope11(b,t):
    return week(t)
async def place(connect,c,u,b):
    picks=b['picks'];k=b['k'];s=b['stake']
    check(re.fullmatch('[a-zA-Z0-9-]{12,64}',b['nonce']))
    check(type(s)==int and 100<=s<=10000000 and type(picks)==list and 1<=len(picks)<=6 and type(k)==int and 1<=k<=len(picks))
    check(k>=2 or len(picks)==1)
    now=time.time();w=scope11(b,now)
    with closing(connect()) as db:
        old=existing(db,c,u,b)
        if old:
            check(db.execute('SELECT w FROM sp_slip WHERE id=?',(old[0],)).fetchone()[0]==w,'Купон уже принят с другого счёта')
            return old[0]
        check(s<=balance(db,c,u,w),'Недостаточно виртуальных ₽')
        check(not db.execute('SELECT 1 FROM sp_slip WHERE c=? AND u=? AND t>?',(c,u,now-3)).fetchone(),'Подожди 3 секунды')
    ids=[p['id'] for p in picks]
    check(all(type(i)==int and i in feed.events for i in ids) and len(ids)==len(set(ids)))
    check(all(playable(feed.events[i],now) for i in ids),'Приём приостановлен. Обнови линию')
    accepted={i:dict(feed.events[i]) for i in ids}
    if any(feed.events[i]['s']=='Live' for i in ids):await asyncio.sleep(3)
    fresh=list(await asyncio.gather(*(feed.one(i,True) for i in ids)))
    miss=[j for j,x in enumerate(fresh) if not x]
    if miss:
        # One retry for matches the API did not answer, then give up with the match named.
        await asyncio.sleep(0.6)
        for j,x in zip(miss,await asyncio.gather(*(feed.one(ids[j],True) for j in miss))):fresh[j]=x
    t=int(time.time())
    check(scope11(b,t)==w and week(t)==week(now),'Началась новая неделя')
    legs=[];changes=[]
    for p,x in zip(picks,fresh):
        known=accepted[p['id']];title=known['h']+' — '+known['a']
        check(x,'SStats не ответил по матчу «'+title+'». Попробуй ещё раз через минуту')
        mid=p['mid']
        check(type(mid)==int and mid in MARKETS and type(p.get('price')) in (int,float))
        check(playable(x,t) and x['score']==p['score'] and x['s']==p['s'] and x['t']==p['t'],'Матч «'+title+'» начался или сменился счёт. Выбери исход заново')
        price=x['o'].get(mid)
        # A higher price is accepted at the new value, as bookmakers do; a lower or closed market needs the player's OK.
        if price is None or price<p['price']:
            changes.append(dict(id=p['id'],mid=mid,price=price))
            continue
        check(x['id']==p['id'] and (x['h'],x['a'],x['l'])==(known['h'],known['a'],known['l']),'Изменились команды матча')
        legs.append(dict(league=L[x['l']],gid=x.get('gid'),id=x['id'],t=x['t'],title=x['h']+' — '+x['a'],mid=mid,label=MARKETS[mid][3],price=price,live=x['s']=='Live',dm10=b.get('dm10') is True))
    if changes:raise Reject('Коэффициенты изменились. Проверь купон и подтверди ещё раз',changes=changes)
    check(payout(s,k,[dict(l,r=1) for l in legs])<=10**12,'Слишком большой коэффициент')
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        old=existing(db,c,u,b)
        if old:
            check(db.execute('SELECT w FROM sp_slip WHERE id=?',(old[0],)).fetchone()[0]==w,'Купон уже принят с другого счёта')
            return old[0]
        check(s<=balance(db,c,u,w),'Недостаточно виртуальных ₽')
        check(not db.execute('SELECT 1 FROM sp_slip WHERE c=? AND u=? AND t>?',(c,u,t-3)).fetchone(),'Подожди 3 секунды')
        own=max(0,s-bank.weekly(db,c,u,w))
        check(b.get('fromSafe',0)==own,'Проверь сумму из кошелька и открой купон заново')
        bank.collect(db,t)
        sid=db.execute('INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs) VALUES(?,?,?,?,?,?,?,?)',(c,u,w,t,b['nonce'],k,s,json.dumps(legs,ensure_ascii=False))).lastrowid
        bank.fund(db,c,u,w,t,sid)
        import season
        season.bet(db,c,u,t,s,'sport')   # Новогодний сезон: ❄ and tree toys for the stake
        return sid
def install(app,connect,auth):
    busy=set()
    async def api(request):
        try:
            b=await request.json()
            key,u,n,_=await asyncio.to_thread(auth,b['auth'])
            with closing(connect()) as db,db:
                c=db.execute('SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()[0]
                if b.get('view')!='ticker' and bank.economy.started(db,c):
                    bank.ensure(db,c,u,n)
                    bank.daily(db,c,u,int(time.time()))
                if b.get('view')!='ticker' and db.execute('SELECT n FROM sp_people WHERE c=? AND u=?',(c,u)).fetchone()!=(n,):member(db,c,u,n)
            feed.touch()
            if 'arena' in b or 'period' in b:
                check('cashout' not in b and 'picks' not in b)
                with closing(connect()) as db,db:
                    now=int(time.time())
                    if 'period' in b:
                        check(b['period'] in ('day','week','month','all'))
                        data=arena.analytics(db,c,u,b['period'],now)
                    else:
                        db.execute('BEGIN' if b['arena']=='view' else 'BEGIN IMMEDIATE')
                        data=arena.contest(db,c,u,b,now)
                return web.json_response(data,headers={'Cache-Control':'no-store'})
            if b.get('view')=='ticker':
                ids=b.get('ids',[])[:4]
                return web.json_response({'list':ticker10(connect,c,u,ids)},headers={'Cache-Control':'no-store'})
            if 'match' in b:
                i=b['match'];x=feed.events.get(i)
                check(x and abs(time.time()-x['t'])<8*86400,'Матч пока не загружен')
                if 'team10' in b:return web.json_response(await team10(x,b['team10'],connect,c,u,scope11(b,time.time())<0))
                info=await detail9(x,b.get('tab'))
                with closing(connect()) as db,db:
                    if 'dm' in b:
                        kinds=b['dm'];check(isinstance(kinds,list) and all(t in ('goal','card','sub','end','start') for t in kinds))
                        db.execute('DELETE FROM sp_person10 WHERE c=? AND u=? AND i=?',(c,u,i))
                        if kinds:
                            check(info.get('seen') and x.get('gid') and x['s'] in ('Live','NotStarted') and db.execute('SELECT COUNT(*) FROM sp_person10 WHERE u=?',(u,)).fetchone()[0]<3,'До трёх подписок с протоколом')
                            seen=[e['id'] for e in info.get('events',[])]
                            if x['s']=='Live':seen.append('start')
                            db.execute('INSERT INTO sp_person10 VALUES(?,?,?,?,?,?,?)',(c,u,i,x['gid'],x['t']+14400,json.dumps(seen),json.dumps(kinds)))
                    dm=db.execute('SELECT kinds FROM sp_person10 WHERE c=? AND u=? AND i=?',(c,u,i)).fetchone()
                    info['dm']=json.loads(dm[0]) if dm else []
                    info['mine']=[l for row in slips(db,c,u,scope11(b,time.time()),'mine') if row['pay'] is None for l in row['legs'] if l['id']==i]
                    if b.get('follow') is False:db.execute('DELETE FROM sp_watch WHERE c=? AND i=?',(c,i))
                    if b.get('follow') is True:
                        check(x['s']=='Live' and info.get('seen') and x.get('gid'),'Подписка доступна во время матча с событиями')
                        check(db.execute('SELECT COUNT(*) FROM sp_watch WHERE c=?',(c,)).fetchone()[0]<2,'В группе уже две трансляции')
                        db.execute('INSERT OR IGNORE INTO sp_watch VALUES(?,?,?,?,?)',(c,i,x['gid'],x['t']+14400,json.dumps([e['id'] for e in info['events']])))
                    info['follow']=bool(db.execute('SELECT 1 FROM sp_watch WHERE c=? AND i=?',(c,i)).fetchone())
                response=web.json_response(info,headers={'Cache-Control':'no-store'})
                response.enable_compression()
                return response
            receipt=None
            if 'cashout' in b:
                check(u not in busy and 'picks' not in b,'Дождись проверки')
                busy.add(u)
                try:await cashout10(connect,c,u,b)
                finally:busy.discard(u)
            if 'picks' in b:
                check(u not in busy,'Купон уже проверяется')
                busy.add(u)
                try:receipt=await place(connect,c,u,b)
                finally:busy.discard(u)
            now=int(time.time());w=scope11(b,now)
            with closing(connect()) as db:
                db.execute('BEGIN')
                out=dict(walletOnly=bool(bank.economy.started(db,c)),u=u,t=now,source='SStats',lineSeen=feed.last_line,providerSeen=feed.last,retryAt=int(feed.until) if feed.until>now else None,w=week(now),base=bank.base(db,c,u,week(now)),balance=balance(db,c,u,w),receipt=receipt,status=feed.status())
                out['weekly']=out['balance']-bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u)
                out['profit'],out['held']=db.execute('SELECT coalesce(sum(coalesce(pay-stake,0)),0),coalesce(sum(case when pay is null then stake else 0 end),0) FROM sp_slip WHERE c=? AND u=? AND w=?',(c,u,w)).fetchone()
                if out['walletOnly']:
                    out['profit']-=bank.first(db,'SELECT coalesce(sum(max(0,pay-stake)*2/100),0) FROM sp_slip WHERE c=? AND u=? AND w=? AND pay IS NOT NULL',c,u,w)
                if b.get('view')=='stats':
                    graph=[0 if w<0 else bank.base(db,c,u,w)]
                    for delta, in db.execute('SELECT pay-stake FROM sp_slip WHERE c=? AND u=? AND w=? AND pay IS NOT NULL ORDER BY done,id',(c,u,w)):
                        graph.append(graph[-1]+delta-(max(0,delta)*2//100 if out['walletOnly'] else 0))
                    out.update(analytics=numbers9(db,c,u,w<0),rows=forecast10(db,c,w,board(db,c,w)),awards=awards10(db,c,w),all=board(db,c,w if w<0 else 0),graph=graph[-200:],**{k:slips(db,c,u,w,k) for k in ('mine','friends','archive')})
                else:
                    line=feed.line()
                    out.update(finished=sorted([dict(x,o={}) for x in feed.events.copy().values() if x["s"]=="Finished"],key=lambda x:-x["t"])[:60],line=line,leagues=L,markets={i:[MARKETS[i][0],MARKETS[i][3]] for i in {v for x in line for v in x['o']}})
            response=web.json_response(out,headers={'Cache-Control':'no-store'})
            response.enable_compression()
            return response
        except Reject as e:return web.json_response({'error':str(e),**e.extra},status=409)
        except Exception as e:
            print('Sport',type(e).__name__,flush=True)
            return web.json_response({'error':'Открой раздел заново через /sport в группе'},status=400)
    async def worker(app):
        task=asyncio.create_task(feed.run(connect))
        watcher=asyncio.create_task(watches9(connect))
        yield
        watcher.cancel()
        with suppress(asyncio.CancelledError):await watcher
        task.cancel()
        with suppress(asyncio.CancelledError):await task
    app.cleanup_ctx.append(worker)
    app.router.add_post('/sport-api',api)

# Match centre: one shared cache per provider resource.
cache9={};locks9={};ticks9={}
async def fetch9(path,ttl,**args):
    key=(path,tuple(args.items()))
    if len(cache9)>700:
        for i in list(cache9):
            if cache9[i][0]<time.time()-900:cache9.pop(i,None);locks9.pop(i,None)
    async with locks9.setdefault(key,asyncio.Lock()):
        until,val,seen=cache9.get(key,(0,None,0))
        if time.time()>until:
            old=feed.error
            if time.time()<feed.until or len([t for t in feed.calls if t>time.time()-60])>=max(1,feed.budget.background-2):return val,seen
            data=await feed.get(path,**args)
            if data is not None:val=data;seen=int(time.time())
            elif feed.error=='нет данных API':feed.error=old
            cache9[key]=(time.time()+(ttl if data is not None else min(60,ttl)),val,seen)
        return val,seen

def center9(d):
    g=d['game']
    events=sorted(d.get('events') or [],key=lambda e:(e.get('elapsed') or 0,e.get('extra') or 0,e.get('id') or 0))
    return dict(teams=[g['homeTeam'],g['awayTeam']],events=events,formation=d.get('lineups') or {},players=d.get('lineupPlayers') or [],stats=d.get('statistics') or {},personal=d.get('playerStats') or [],ref=g.get('refereeName') or d.get('refereeName'),venue=(d.get('venue') or {}).get('name'))
async def detail9(x,tab):
    result=dict(match=dict(x,o=x['o'] if playable(x,time.time()) else {}),ticks=list(ticks9.get(x['id'],[])))
    if not x.get('gid'):return result
    gid=x['gid']
    d,seen=await fetch9('games/'+str(gid),12 if x['s']=='Live' else 120)
    if not d or not linked_game(x,d.get('game',{})):return result
    result.update(center9(d),seen=seen,round=d['game'].get('roundName'))
    g=d['game'];ids=[z['id'] for z in result['teams']]
    if tab=='teams':
        result['missing']=(await fetch9('Games/injuries',300,gameId=gid))[0] or []
    if tab=='stats' and g.get('flashId'):
        m,_=await fetch9('Ls/GameMomentum',45,id=g['flashId'])
        result['pressure']=(m or {}).get('points') or []
    if tab=='h2h':
        async def recent(**kwargs):
            games,_=await fetch9('games/list',900,Ended='true',Order=-1,Limit=6,**kwargs)
            return [[z['dateUtc'],z['homeTeam']['name'],z.get('homeResult'),z.get('awayResult'),z['awayTeam']['name']] for z in games or [] if z['id']!=gid][:5]
        result['series']=await asyncio.gather(recent(BothTeams=','.join(map(str,ids))),*(recent(Team=i) for i in ids))
    if tab=='rank' and g.get('season',{}).get('year'):
        year=g['season']['year']
        (tables,_),(fixtures,_)=await asyncio.gather(fetch9('Seasons/standings',900,leagueId=x['l'],year=year),fetch9('games/list',3600,LeagueId=x['l'],Year=year,Limit=200))
        result['names']={t['id']:t['name'] for z in fixtures or [] for t in (z['homeTeam'],z['awayTeam'])}
        result['tables']=(tables or {}).get('tables',[])
    return result

async def watches9(connect):
    while True:
        try:
            now=int(time.time())
            with closing(connect()) as db,db:
                db.execute("DELETE FROM sp_watch WHERE expiry<?",(now,))
                db.execute('DELETE FROM sp_person10 WHERE expiry<?',(now,))
                items=db.execute('SELECT i,gid FROM sp_watch UNION SELECT i,gid FROM sp_person10 WHERE expiry<=?',(now+14430,)).fetchall()
            for i,gid in items:
                x=feed.events.get(i)
                d,_=await fetch9('games/'+str(gid),15 if not x or x['t']<=now else 30)
                if not d:continue
                g=d['game']
                events=center9(d)['events']
                with closing(connect()) as db,db:
                    dispatch10(db,g,i,events)
                    for c,prev in db.execute('SELECT c,seen FROM sp_watch WHERE i=?',(i,)).fetchall():
                        seen=set(json.loads(prev));lines=[]
                        for e in events:
                            if e['id'] in seen:continue
                            seen.add(e['id'])
                            lines.append(str(e['elapsed'])+('+'+str(e['extra']) if e.get('extra') else '')+'′ '+event9(e))
                        end=g.get('statusName','').startswith('Finished')
                        if lines or end:
                            content=header10(g,end)+'\n'+'\n'.join(minute10(e)+event9(e) for e in events[-8:])
                            notify(db,c,'[P28:'+str(i)+']'+content)
                        if end:db.execute('DELETE FROM sp_watch WHERE i=? AND c=?',(i,c))
                        else:db.execute('UPDATE sp_watch SET seen=? WHERE i=? AND c=?',(json.dumps(list(seen)),i,c))
        except Exception as e:print('Sport updates',type(e).__name__)
        await asyncio.sleep(16)
def event9(e):
    label={'Normal Goal':'⚽ Гол','Penalty':'⚽ Пенальти','Yellow Card':'🟨','Red Card':'🟥','Own Goal':'Автогол','Missed Penalty':'Пенальти мимо'}.get(e.get('name'),e.get('name') or 'Событие')
    player=(e.get('player') or {}).get('name','')
    other=(e.get('assistPlayer') or {}).get('name','')
    return ('🔄 '+player+' → '+other if e.get('type')==3 else label+' '+player+(' · '+other if other else ''))
def numbers9(db,c,u,free=False):
    peak=best=won=run=streak=net=total=0
    leagues={};teams={};weeks={}
    wallet=bank.economy.started(db,c)
    for w,s,p,raw in db.execute('SELECT w,stake,pay,legs FROM sp_slip WHERE c=? AND u=? AND (w<0)=? AND pay IS NOT NULL ORDER BY done,id',(c,u,int(free))):
        if wallet:p-=max(0,p-s)*bank.SPORT_FEE//100
        if p>s:peak=max(peak,round(p/s,2))
        total+=1;net+=p-s;won+=p>s;best=max(best,p-s);run=run+1 if p>s else 0;streak=max(run,streak)
        if w>0:weeks[w]=weeks.get(w,0)+p-s
        legs=json.loads(raw)
        for l in legs:
            if l.get('league'):leagues[l['league']]=leagues.get(l['league'],0)+1
        if len(legs)==1 and legs[0]['label'] in ('П1','П2'):
            n=legs[0]['title'].split(' — ')[int(legs[0]['label'][-1])-1]
            teams[n]=teams.get(n,0)+p-s
    return dict(peak=peak,total=total,won=won,net=net,best=best,streak=streak,weeks=list(sorted(weeks.items()))[-10:],league=max(leagues,key=leagues.get,default='—'),team=max(teams,key=teams.get,default='—'))


# The paired feeds use different match IDs. Never grade an advanced market
# from a result that cannot be positively linked to the accepted match.
EXTRA10={8248: ('First1X2', '1', None, '1Т П1'), 8249: ('Second1X2', '1', None, '2Т П1'), 8251: ('First1X2', '2', None, '1Т П2'), 8252: ('Second1X2', '2', None, '2Т П2'), 8254: ('First1X2', 'X', None, '1Т Х'), 8255: ('Second1X2', 'X', None, '2Т Х'), 163: ('FirstTotal', 'Over', 0.5, '1Т ТБ 0.5'), 164: ('FirstTotal', 'Over', 1.0, '1Т ТБ 1.0'), 165: ('FirstTotal', 'Over', 1.5, '1Т ТБ 1.5'), 166: ('FirstTotal', 'Over', 2.0, '1Т ТБ 2.0'), 167: ('FirstTotal', 'Over', 2.5, '1Т ТБ 2.5'), 168: ('FirstTotal', 'Over', 3.0, '1Т ТБ 3.0'), 169: ('FirstTotal', 'Over', 3.5, '1Т ТБ 3.5'), 170: ('FirstTotal', 'Over', 4.0, '1Т ТБ 4.0'), 171: ('FirstTotal', 'Over', 4.5, '1Т ТБ 4.5'), 172: ('FirstTotal', 'Over', 5.0, '1Т ТБ 5.0'), 173: ('FirstTotal', 'Over', 5.5, '1Т ТБ 5.5'), 174: ('FirstTotal', 'Over', 6.0, '1Т ТБ 6.0'), 175: ('FirstTotal', 'Over', 6.5, '1Т ТБ 6.5'), 176: ('FirstTotal', 'Over', 7.0, '1Т ТБ 7.0'), 177: ('FirstTotal', 'Over', 7.5, '1Т ТБ 7.5'), 178: ('FirstTotal', 'Over', 8.0, '1Т ТБ 8.0'), 179: ('FirstTotal', 'Over', 8.5, '1Т ТБ 8.5'), 180: ('FirstTotal', 'Over', 9.0, '1Т ТБ 9.0'), 181: ('FirstTotal', 'Over', 9.5, '1Т ТБ 9.5'), 182: ('FirstTotal', 'Over', 10.0, '1Т ТБ 10.0'), 183: ('FirstTotal', 'Over', 10.5, '1Т ТБ 10.5'), 184: ('FirstTotal', 'Over', 11.0, '1Т ТБ 11.0'), 185: ('FirstTotal', 'Over', 11.5, '1Т ТБ 11.5'), 186: ('FirstTotal', 'Over', 12.0, '1Т ТБ 12.0'), 187: ('FirstTotal', 'Over', 12.5, '1Т ТБ 12.5'), 188: ('SecondTotal', 'Over', 0.5, '2Т ТБ 0.5'), 189: ('SecondTotal', 'Over', 1.0, '2Т ТБ 1.0'), 190: ('SecondTotal', 'Over', 1.5, '2Т ТБ 1.5'), 191: ('SecondTotal', 'Over', 2.0, '2Т ТБ 2.0'), 192: ('SecondTotal', 'Over', 2.5, '2Т ТБ 2.5'), 193: ('SecondTotal', 'Over', 3.0, '2Т ТБ 3.0'), 194: ('SecondTotal', 'Over', 3.5, '2Т ТБ 3.5'), 195: ('SecondTotal', 'Over', 4.0, '2Т ТБ 4.0'), 196: ('SecondTotal', 'Over', 4.5, '2Т ТБ 4.5'), 197: ('SecondTotal', 'Over', 5.0, '2Т ТБ 5.0'), 198: ('SecondTotal', 'Over', 5.5, '2Т ТБ 5.5'), 199: ('SecondTotal', 'Over', 6.0, '2Т ТБ 6.0'), 200: ('SecondTotal', 'Over', 6.5, '2Т ТБ 6.5'), 201: ('SecondTotal', 'Over', 7.0, '2Т ТБ 7.0'), 202: ('SecondTotal', 'Over', 7.5, '2Т ТБ 7.5'), 203: ('SecondTotal', 'Over', 8.0, '2Т ТБ 8.0'), 204: ('SecondTotal', 'Over', 8.5, '2Т ТБ 8.5'), 205: ('SecondTotal', 'Over', 9.0, '2Т ТБ 9.0'), 206: ('SecondTotal', 'Over', 9.5, '2Т ТБ 9.5'), 207: ('SecondTotal', 'Over', 10.0, '2Т ТБ 10.0'), 208: ('SecondTotal', 'Over', 10.5, '2Т ТБ 10.5'), 209: ('SecondTotal', 'Over', 11.0, '2Т ТБ 11.0'), 210: ('SecondTotal', 'Over', 11.5, '2Т ТБ 11.5'), 211: ('SecondTotal', 'Over', 12.0, '2Т ТБ 12.0'), 212: ('SecondTotal', 'Over', 12.5, '2Т ТБ 12.5'), 238: ('FirstTotal', 'Under', 0.5, '1Т ТМ 0.5'), 239: ('FirstTotal', 'Under', 1.0, '1Т ТМ 1.0'), 240: ('FirstTotal', 'Under', 1.5, '1Т ТМ 1.5'), 241: ('FirstTotal', 'Under', 2.0, '1Т ТМ 2.0'), 242: ('FirstTotal', 'Under', 2.5, '1Т ТМ 2.5'), 243: ('FirstTotal', 'Under', 3.0, '1Т ТМ 3.0'), 244: ('FirstTotal', 'Under', 3.5, '1Т ТМ 3.5'), 245: ('FirstTotal', 'Under', 4.0, '1Т ТМ 4.0'), 246: ('FirstTotal', 'Under', 4.5, '1Т ТМ 4.5'), 247: ('FirstTotal', 'Under', 5.0, '1Т ТМ 5.0'), 248: ('FirstTotal', 'Under', 5.5, '1Т ТМ 5.5'), 249: ('FirstTotal', 'Under', 6.0, '1Т ТМ 6.0'), 250: ('FirstTotal', 'Under', 6.5, '1Т ТМ 6.5'), 251: ('FirstTotal', 'Under', 7.0, '1Т ТМ 7.0'), 252: ('FirstTotal', 'Under', 7.5, '1Т ТМ 7.5'), 253: ('FirstTotal', 'Under', 8.0, '1Т ТМ 8.0'), 254: ('FirstTotal', 'Under', 8.5, '1Т ТМ 8.5'), 255: ('FirstTotal', 'Under', 9.0, '1Т ТМ 9.0'), 256: ('FirstTotal', 'Under', 9.5, '1Т ТМ 9.5'), 257: ('FirstTotal', 'Under', 10.0, '1Т ТМ 10.0'), 258: ('FirstTotal', 'Under', 10.5, '1Т ТМ 10.5'), 259: ('FirstTotal', 'Under', 11.0, '1Т ТМ 11.0'), 260: ('FirstTotal', 'Under', 11.5, '1Т ТМ 11.5'), 261: ('FirstTotal', 'Under', 12.0, '1Т ТМ 12.0'), 262: ('FirstTotal', 'Under', 12.5, '1Т ТМ 12.5'), 263: ('SecondTotal', 'Under', 0.5, '2Т ТМ 0.5'), 264: ('SecondTotal', 'Under', 1.0, '2Т ТМ 1.0'), 265: ('SecondTotal', 'Under', 1.5, '2Т ТМ 1.5'), 266: ('SecondTotal', 'Under', 2.0, '2Т ТМ 2.0'), 267: ('SecondTotal', 'Under', 2.5, '2Т ТМ 2.5'), 268: ('SecondTotal', 'Under', 3.0, '2Т ТМ 3.0'), 269: ('SecondTotal', 'Under', 3.5, '2Т ТМ 3.5'), 270: ('SecondTotal', 'Under', 4.0, '2Т ТМ 4.0'), 271: ('SecondTotal', 'Under', 4.5, '2Т ТМ 4.5'), 272: ('SecondTotal', 'Under', 5.0, '2Т ТМ 5.0'), 273: ('SecondTotal', 'Under', 5.5, '2Т ТМ 5.5'), 274: ('SecondTotal', 'Under', 6.0, '2Т ТМ 6.0'), 275: ('SecondTotal', 'Under', 6.5, '2Т ТМ 6.5'), 276: ('SecondTotal', 'Under', 7.0, '2Т ТМ 7.0'), 277: ('SecondTotal', 'Under', 7.5, '2Т ТМ 7.5'), 278: ('SecondTotal', 'Under', 8.0, '2Т ТМ 8.0'), 279: ('SecondTotal', 'Under', 8.5, '2Т ТМ 8.5'), 280: ('SecondTotal', 'Under', 9.0, '2Т ТМ 9.0'), 281: ('SecondTotal', 'Under', 9.5, '2Т ТМ 9.5'), 282: ('SecondTotal', 'Under', 10.0, '2Т ТМ 10.0'), 283: ('SecondTotal', 'Under', 10.5, '2Т ТМ 10.5'), 284: ('SecondTotal', 'Under', 11.0, '2Т ТМ 11.0'), 285: ('SecondTotal', 'Under', 11.5, '2Т ТМ 11.5'), 286: ('SecondTotal', 'Under', 12.0, '2Т ТМ 12.0'), 287: ('SecondTotal', 'Under', 12.5, '2Т ТМ 12.5'), 721: ('Corners', 'Over', 0.5, 'Угл. Б 0.5'), 722: ('Corners', 'Over', 1.0, 'Угл. Б 1.0'), 723: ('Corners', 'Over', 1.5, 'Угл. Б 1.5'), 724: ('Corners', 'Over', 2.0, 'Угл. Б 2.0'), 725: ('Corners', 'Over', 2.5, 'Угл. Б 2.5'), 726: ('Corners', 'Over', 3.0, 'Угл. Б 3.0'), 727: ('Corners', 'Over', 3.5, 'Угл. Б 3.5'), 728: ('Corners', 'Over', 4.0, 'Угл. Б 4.0'), 729: ('Corners', 'Over', 4.5, 'Угл. Б 4.5'), 730: ('Corners', 'Over', 5.0, 'Угл. Б 5.0'), 731: ('Corners', 'Over', 5.5, 'Угл. Б 5.5'), 732: ('Corners', 'Over', 6.0, 'Угл. Б 6.0'), 733: ('Corners', 'Over', 6.5, 'Угл. Б 6.5'), 734: ('Corners', 'Over', 7.0, 'Угл. Б 7.0'), 735: ('Corners', 'Over', 7.5, 'Угл. Б 7.5'), 736: ('Corners', 'Over', 8.0, 'Угл. Б 8.0'), 737: ('Corners', 'Over', 8.5, 'Угл. Б 8.5'), 738: ('Corners', 'Over', 9.0, 'Угл. Б 9.0'), 739: ('Corners', 'Over', 9.5, 'Угл. Б 9.5'), 740: ('Corners', 'Over', 10.0, 'Угл. Б 10.0'), 741: ('Corners', 'Over', 10.5, 'Угл. Б 10.5'), 742: ('Corners', 'Over', 11.0, 'Угл. Б 11.0'), 743: ('Corners', 'Over', 11.5, 'Угл. Б 11.5'), 744: ('Corners', 'Over', 12.0, 'Угл. Б 12.0'), 745: ('Corners', 'Over', 12.5, 'Угл. Б 12.5'), 746: ('Corners', 'Over', 13.0, 'Угл. Б 13.0'), 747: ('Corners', 'Over', 13.5, 'Угл. Б 13.5'), 748: ('Corners', 'Over', 14.0, 'Угл. Б 14.0'), 749: ('Corners', 'Over', 14.5, 'Угл. Б 14.5'), 750: ('Corners', 'Over', 15.0, 'Угл. Б 15.0'), 751: ('Corners', 'Over', 15.5, 'Угл. Б 15.5'), 752: ('Corners', 'Over', 16.0, 'Угл. Б 16.0'), 753: ('Corners', 'Over', 16.5, 'Угл. Б 16.5'), 754: ('Corners', 'Over', 17.0, 'Угл. Б 17.0'), 755: ('Corners', 'Over', 17.5, 'Угл. Б 17.5'), 756: ('Corners', 'Over', 18.0, 'Угл. Б 18.0'), 757: ('Corners', 'Over', 18.5, 'Угл. Б 18.5'), 758: ('Corners', 'Over', 19.0, 'Угл. Б 19.0'), 759: ('Corners', 'Over', 19.5, 'Угл. Б 19.5'), 760: ('Corners', 'Over', 20.0, 'Угл. Б 20.0'), 761: ('Corners', 'Over', 20.5, 'Угл. Б 20.5'), 762: ('Corners', 'Over', 21.0, 'Угл. Б 21.0'), 763: ('Corners', 'Over', 21.5, 'Угл. Б 21.5'), 764: ('Corners', 'Over', 22.0, 'Угл. Б 22.0'), 765: ('Corners', 'Over', 22.5, 'Угл. Б 22.5'), 766: ('Corners', 'Over', 23.0, 'Угл. Б 23.0'), 767: ('Corners', 'Over', 23.5, 'Угл. Б 23.5'), 768: ('Corners', 'Over', 24.0, 'Угл. Б 24.0'), 769: ('Corners', 'Over', 24.5, 'Угл. Б 24.5'), 770: ('Corners', 'Over', 25.0, 'Угл. Б 25.0'), 771: ('Corners', 'Over', 25.5, 'Угл. Б 25.5'), 874: ('Corners', 'Under', 0.5, 'Угл. М 0.5'), 875: ('Corners', 'Under', 1.0, 'Угл. М 1.0'), 876: ('Corners', 'Under', 1.5, 'Угл. М 1.5'), 877: ('Corners', 'Under', 2.0, 'Угл. М 2.0'), 878: ('Corners', 'Under', 2.5, 'Угл. М 2.5'), 879: ('Corners', 'Under', 3.0, 'Угл. М 3.0'), 880: ('Corners', 'Under', 3.5, 'Угл. М 3.5'), 881: ('Corners', 'Under', 4.0, 'Угл. М 4.0'), 882: ('Corners', 'Under', 4.5, 'Угл. М 4.5'), 883: ('Corners', 'Under', 5.0, 'Угл. М 5.0'), 884: ('Corners', 'Under', 5.5, 'Угл. М 5.5'), 885: ('Corners', 'Under', 6.0, 'Угл. М 6.0'), 886: ('Corners', 'Under', 6.5, 'Угл. М 6.5'), 887: ('Corners', 'Under', 7.0, 'Угл. М 7.0'), 888: ('Corners', 'Under', 7.5, 'Угл. М 7.5'), 889: ('Corners', 'Under', 8.0, 'Угл. М 8.0'), 890: ('Corners', 'Under', 8.5, 'Угл. М 8.5'), 891: ('Corners', 'Under', 9.0, 'Угл. М 9.0'), 892: ('Corners', 'Under', 9.5, 'Угл. М 9.5'), 893: ('Corners', 'Under', 10.0, 'Угл. М 10.0'), 894: ('Corners', 'Under', 10.5, 'Угл. М 10.5'), 895: ('Corners', 'Under', 11.0, 'Угл. М 11.0'), 896: ('Corners', 'Under', 11.5, 'Угл. М 11.5'), 897: ('Corners', 'Under', 12.0, 'Угл. М 12.0'), 898: ('Corners', 'Under', 12.5, 'Угл. М 12.5'), 899: ('Corners', 'Under', 13.0, 'Угл. М 13.0'), 900: ('Corners', 'Under', 13.5, 'Угл. М 13.5'), 901: ('Corners', 'Under', 14.0, 'Угл. М 14.0'), 902: ('Corners', 'Under', 14.5, 'Угл. М 14.5'), 903: ('Corners', 'Under', 15.0, 'Угл. М 15.0'), 904: ('Corners', 'Under', 15.5, 'Угл. М 15.5'), 905: ('Corners', 'Under', 16.0, 'Угл. М 16.0'), 906: ('Corners', 'Under', 16.5, 'Угл. М 16.5'), 907: ('Corners', 'Under', 17.0, 'Угл. М 17.0'), 908: ('Corners', 'Under', 17.5, 'Угл. М 17.5'), 909: ('Corners', 'Under', 18.0, 'Угл. М 18.0'), 910: ('Corners', 'Under', 18.5, 'Угл. М 18.5'), 911: ('Corners', 'Under', 19.0, 'Угл. М 19.0'), 912: ('Corners', 'Under', 19.5, 'Угл. М 19.5'), 913: ('Corners', 'Under', 20.0, 'Угл. М 20.0'), 914: ('Corners', 'Under', 20.5, 'Угл. М 20.5'), 915: ('Corners', 'Under', 21.0, 'Угл. М 21.0'), 916: ('Corners', 'Under', 21.5, 'Угл. М 21.5'), 917: ('Corners', 'Under', 22.0, 'Угл. М 22.0'), 918: ('Corners', 'Under', 22.5, 'Угл. М 22.5'), 919: ('Corners', 'Under', 23.0, 'Угл. М 23.0'), 920: ('Corners', 'Under', 23.5, 'Угл. М 23.5'), 921: ('Corners', 'Under', 24.0, 'Угл. М 24.0'), 922: ('Corners', 'Under', 24.5, 'Угл. М 24.5'), 923: ('Corners', 'Under', 25.0, 'Угл. М 25.0'), 924: ('Corners', 'Under', 25.5, 'Угл. М 25.5'), 1137: ('Yellow', 'Over', 0.5, 'ЖК Б 0.5'), 1138: ('Yellow', 'Over', 1.0, 'ЖК Б 1.0'), 1139: ('Yellow', 'Over', 1.5, 'ЖК Б 1.5'), 1140: ('Yellow', 'Over', 2.0, 'ЖК Б 2.0'), 1141: ('Yellow', 'Over', 2.5, 'ЖК Б 2.5'), 1142: ('Yellow', 'Over', 3.0, 'ЖК Б 3.0'), 1143: ('Yellow', 'Over', 3.5, 'ЖК Б 3.5'), 1144: ('Yellow', 'Over', 4.0, 'ЖК Б 4.0'), 1145: ('Yellow', 'Over', 4.5, 'ЖК Б 4.5'), 1146: ('Yellow', 'Over', 5.0, 'ЖК Б 5.0'), 1147: ('Yellow', 'Over', 5.5, 'ЖК Б 5.5'), 1148: ('Yellow', 'Over', 6.0, 'ЖК Б 6.0'), 1149: ('Yellow', 'Over', 6.5, 'ЖК Б 6.5'), 1150: ('Yellow', 'Over', 7.0, 'ЖК Б 7.0'), 1151: ('Yellow', 'Over', 7.5, 'ЖК Б 7.5'), 1152: ('Yellow', 'Over', 8.0, 'ЖК Б 8.0'), 1153: ('Yellow', 'Over', 8.5, 'ЖК Б 8.5'), 1154: ('Yellow', 'Over', 9.0, 'ЖК Б 9.0'), 1155: ('Yellow', 'Over', 9.5, 'ЖК Б 9.5'), 1156: ('Yellow', 'Over', 10.0, 'ЖК Б 10.0'), 1157: ('Yellow', 'Over', 10.5, 'ЖК Б 10.5'), 1158: ('Yellow', 'Over', 11.0, 'ЖК Б 11.0'), 1159: ('Yellow', 'Over', 11.5, 'ЖК Б 11.5'), 1160: ('Yellow', 'Over', 12.0, 'ЖК Б 12.0'), 1161: ('Yellow', 'Over', 12.5, 'ЖК Б 12.5'), 1212: ('Yellow', 'Under', 0.5, 'ЖК М 0.5'), 1213: ('Yellow', 'Under', 1.0, 'ЖК М 1.0'), 1214: ('Yellow', 'Under', 1.5, 'ЖК М 1.5'), 1215: ('Yellow', 'Under', 2.0, 'ЖК М 2.0'), 1216: ('Yellow', 'Under', 2.5, 'ЖК М 2.5'), 1217: ('Yellow', 'Under', 3.0, 'ЖК М 3.0'), 1218: ('Yellow', 'Under', 3.5, 'ЖК М 3.5'), 1219: ('Yellow', 'Under', 4.0, 'ЖК М 4.0'), 1220: ('Yellow', 'Under', 4.5, 'ЖК М 4.5'), 1221: ('Yellow', 'Under', 5.0, 'ЖК М 5.0'), 1222: ('Yellow', 'Under', 5.5, 'ЖК М 5.5'), 1223: ('Yellow', 'Under', 6.0, 'ЖК М 6.0'), 1224: ('Yellow', 'Under', 6.5, 'ЖК М 6.5'), 1225: ('Yellow', 'Under', 7.0, 'ЖК М 7.0'), 1226: ('Yellow', 'Under', 7.5, 'ЖК М 7.5'), 1227: ('Yellow', 'Under', 8.0, 'ЖК М 8.0'), 1228: ('Yellow', 'Under', 8.5, 'ЖК М 8.5'), 1229: ('Yellow', 'Under', 9.0, 'ЖК М 9.0'), 1230: ('Yellow', 'Under', 9.5, 'ЖК М 9.5'), 1231: ('Yellow', 'Under', 10.0, 'ЖК М 10.0'), 1232: ('Yellow', 'Under', 10.5, 'ЖК М 10.5'), 1233: ('Yellow', 'Under', 11.0, 'ЖК М 11.0'), 1234: ('Yellow', 'Under', 11.5, 'ЖК М 11.5'), 1235: ('Yellow', 'Under', 12.0, 'ЖК М 12.0'), 1236: ('Yellow', 'Under', 12.5, 'ЖК М 12.5'), 8337: ('HTFT', 'Away/Away', None, '2/2'), 8340: ('HTFT', 'Away/Draw', None, '2/Х'), 8343: ('HTFT', 'Away/Home', None, '2/1'), 8346: ('HTFT', 'Draw/Away', None, 'Х/2'), 8349: ('HTFT', 'Draw/Draw', None, 'Х/Х'), 8352: ('HTFT', 'Draw/Home', None, 'Х/1'), 8355: ('HTFT', 'Home/Away', None, '1/2'), 8358: ('HTFT', 'Home/Draw', None, '1/Х'), 8361: ('HTFT', 'Home/Home', None, '1/1')}
MARKETS.update(EXTRA10)
details10={}

def legscore(l,x,score,final=False):
    mid=l['mid']
    if mid not in EXTRA10:return score
    group=MARKETS[mid][0]
    if group in ('Corners','Yellow'):
        info=details10.get(x['id'])
        if not info or not final or info['ft']!=score:return None
        return info.get(group)
    if not final and x.get('sec',0)<2700:
        return score if group.startswith('First') else None
    ht=x.get('ht')
    if not score_pair(ht) or not score_pair(score) or any(a>b for a,b in zip(ht,score)):return None
    if group=='HTFT':return ht+list(score)
    return ht if group.startswith('First') else [a-b for a,b in zip(score,ht)]

async def stats10(x):
    i=x['id']
    if not x.get('gid') or len(details10.get(i,{}))==3:return
    data,_=await fetch9('games/'+str(x['gid']),120)
    if not data:return
    g=data.get('game') or {}
    if not linked_game(x,g) or g.get('statusName')!='Finished':return
    st=data.get('statistics') or {}
    info={'ft':[g.get('homeFTResult'),g.get('awayFTResult')]}
    if not score_pair(info['ft']):return
    for group,k in [('Corners','cornerKicks'),('Yellow','yellowCards')]:
        v=[st.get(k+'Home'),st.get(k+'Away')]
        if all(type(a)==int and a>=0 for a in v):info[group]=v
    if len(info)>1:details10[i]=info

def read10(l,now):
    if 'r' in l:return dict(l)
    i=l['id'];x=feed.events.get(i)
    v=dict(l)
    v['resultDeadline']=l['t']+172800
    if not same_fixture(l,x):
        v['hint']='Проверяем идентификатор и дату матча' if x else 'Ожидаем данные матча'
        if now<feed.until:v['hint']+=' · пауза источника'
        return v
    v['status']=x['s'];v['seen']=x.get('seen',0)
    if x['s']=='Finished':
        v['hint']='Матч завершён · уточняем счёт за 90 минут' if x['l'] in KNOCKOUT and i not in feed.regular else 'Матч завершён · проверяем результат и статистику'
        return v
    if x['s']=='NotStarted':v['hint']='Начало '+datetime.fromtimestamp(l['t'],MSK).strftime('%d.%m %H:%M')+' МСК'
    if x['s']=='Live' and (not score_pair(x['score']) or now-x['seen']>25 or now-x.get('updated',0)>60):v['hint']='Live · данные задерживаются'
    if x['s']!='Live' or not score_pair(x['score']) or now-x['seen']>25 or now-x.get('updated',0)>60 or x['sec']>6000:return v
    v.update(current=x['score'],minute=x['sec']//60)
    score=legscore(l,x,x['score'])
    if score is None:return v
    mid=l['mid']
    g,n,p,_=MARKETS[mid]
    a,b=score[:2]
    r=grade(mid,*score)
    hint='Пока проходит' if r>0 else 'Пока возврат' if not r else 'Пока не проходит'
    if r<0 and g=='BTS' and n=='Yes':hint='Нужны голы обеих' if not a+b else ('Нужен гол гостей' if a else 'Нужен гол хозяев')
    if r<=0 and n=='Over':
        misses=math.floor(p)-({'HomeTeamTotal':a,'AwayTeamTotal':b}.get(g,a+b))+1
        hint='Ещё голов · '+str(misses)+(' от хозяев' if g=='HomeTeamTotal' else ' от гостей' if g=='AwayTeamTotal' else '')
    if r<0 and g=='1X2':hint={'1':'Хозяева должны выйти вперёд','2':'Гости должны выйти вперёд','X':'Нужна ничья'}.get(n,hint)
    v.update(hint=hint,project=r)
    return v

def estimate10(stake,k,legs):
    if any('r' not in l and 'project' not in l for l in legs):return None
    return payout(stake,k,[dict(l,r=l.get('r',l.get('project'))) for l in legs])

def quote10(stake,k,legs,now):
    if k!=len(legs) or not any('r' not in l for l in legs):return None
    q=Decimal(stake)*Decimal('0.92')
    live=False
    for l in legs:
        m=l['mid']
        if 'r' in l:
            if l['r']<0:return None
            if l['r']==1:q*=Decimal(str(l['price']))
            continue
        x=feed.events.get(l['id'])
        if m not in (8250,8253,8256,8259,8262) or not x or not playable(x,now) or not x['o'].get(m) or not same_fixture(l,x):return None
        if x['s']=='Live' and (x.get('suspended') or now-x.get('updated',0)>20 or now<x['seen']):return None
        live|=x['s']=='Live'
        q*=Decimal(str(l['price']))/Decimal(str(x['o'][m]))
    return int(q) if live and int(q)>0 else None

async def cashout10(connect,c,u,b):
    sid=b.get('cashout');amt=b.get('amount')
    pct=b.get('percent',100)
    check(type(sid)==type(amt)==int and amt>0 and type(pct) is int and pct in (25,50,75,100))
    args=(c,u,sid,scope11(b,time.time()))
    sql='SELECT stake,k,legs FROM sp_slip WHERE c=? AND u=? AND id=? AND w=? AND pay IS NULL'
    with closing(connect()) as db:row=db.execute(sql,args).fetchone()
    check(row,'Купон закрыт или недоступен')
    legs=json.loads(row[2])
    part=row[0]*pct//100
    check(part>0 and (pct==100 or b.get('original')==row[0]),'Сумма купона изменилась')
    check(quote10(part,row[1],legs,time.time())==amt,'Предложение изменилось')
    def snapshots():
        return [(x['s'],x['t'],tuple(x['score']),x['o'].get(l['mid'])) for l in legs if 'r' not in l
                for x in [feed.events.get(l['id'])] if x]
    before=snapshots()
    await asyncio.sleep(3)
    ids=[l['id'] for l in legs if 'r' not in l]
    fresh=await asyncio.gather(*(feed.one(i,True) for i in ids))
    check(all(fresh),'Нет подтверждения линии')
    now=int(time.time())
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        check(scope11(b,now)==args[-1] and row==db.execute(sql,args).fetchone() and snapshots()==before and quote10(part,row[1],legs,now)==amt,'Предложение изменилось. Проверь купон')
        if pct==100:
            check(db.execute('UPDATE sp_slip SET pay=?,done=? WHERE c=? AND u=? AND id=? AND w=? AND pay IS NULL',(amt,now,*args)).rowcount==1,'Уже рассчитан')
        else:
            # One split only. Preserve the original nonce for retries. Each ruble belongs to exactly one part.
            check(not db.execute('SELECT 1 FROM sp_part WHERE parent=?',(sid,)).fetchone(),'Купон уже разделён')
            child=db.execute('''INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs,pay,done)
                SELECT c,u,w,t,?,k,?,legs,?,? FROM sp_slip WHERE id=?''',('partial:'+str(sid),part,amt,now,sid)).lastrowid
            db.execute('UPDATE sp_slip SET stake=stake-? WHERE id=?',(part,sid))
            db.execute('INSERT INTO sp_part VALUES(?,?,?)',(sid,child,pct))
            fund=db.execute('SELECT own,gain,credit,contract,returned,legacy FROM fund12 WHERE id=?',(sid,)).fetchone()
            if fund:
                own,gain,credit,contract,returned,legacy=fund
                check(not returned and not legacy and 0<=own<=row[0],'Недоступно для этого купона')
                cash=own*part//row[0]
                g=min(cash,gain)
                k=min(cash-g,credit)
                db.execute('UPDATE fund12 SET own=own-?,gain=gain-?,credit=credit-? WHERE id=?',(cash,g,k,sid))
                db.execute('INSERT INTO fund12(id,own,gain,credit,contract) VALUES(?,?,?,?,?)',(child,cash,g,k,contract))
            sid=child
        bank.refund(db,sid,amt,now)
        db.execute('INSERT INTO sp_closed10 VALUES(?,?)',(sid,amt))

def forecast10(db,c,w,rows):
    wallet=bank.economy.started(db,c)
    result={r['u']:r for r in rows}
    for r in rows:r.update(predicted=r['profit'],unpriced=0)
    for u,s,k,raw in db.execute('SELECT u,stake,k,legs FROM sp_slip WHERE c=? AND w=? AND pay IS NULL',(c,w)):
        if u not in result:continue
        val=estimate10(s,k,[read10(l,time.time()) for l in json.loads(raw)])
        if val is None:result[u]['unpriced']+=1
        else:result[u]['predicted']+=val-s-(max(0,val-s)*bank.SPORT_FEE//100 if wallet else 0)
    return rows

def awards10(db,c,w):
    wallet=bank.economy.started(db,c)
    store={}
    for u,n,stake,pay,raw in db.execute('SELECT b.u,p.n,b.stake,b.pay,b.legs FROM sp_slip b JOIN sp_people p ON p.c=b.c AND p.u=b.u WHERE b.c=? AND b.w=? AND pay IS NOT NULL ORDER BY done,id',(c,w)):
        if wallet:pay-=max(0,pay-stake)*bank.SPORT_FEE//100
        v=store.setdefault(u,dict(n=n,count=0,wins=0,net=0,low=0,peak=0,odds=0,back=0))
        v['count']+=1;v['wins']+=pay>stake;v['net']+=pay-stake;v['low']=min(v['low'],v['net'])
        if v['low']<0:v['back']=max(v['back'],v['net']-v['low'])
        v['peak']=max(v['peak'],pay/stake)
        for l in json.loads(raw):
            if l.get('r')==1 and l['mid'] in (8250,8253) and l['price']>=3:v['odds']=max(v['odds'],l['price'])
    if not store:return []
    out=[]
    for title,key in [('Король недели','net'),('Аналитик · от 5 купонов','rate'),('Снайпер','peak'),('Тёмная лошадка · П1/П2 от 3','odds'),('Камбэк недели','back'),('Банкрот недели','loss')]:
        for v in store.values():v.update(rate=v['wins']/v['count'] if v['count']>=5 else 0,loss=-v['net'])
        hi=max(v[key] for v in store.values())
        if hi<=(1 if key=='peak' else 0):continue
        winners=', '.join(v['n'] for v in store.values() if v[key]==hi)
        show=f'{hi:.0%}' if key=='rate' else f'×{hi:.2f}' if key in ('odds','peak') else money(-hi if key=='loss' else hi)
        out.append(f'{title} · {winners} · {show}')
    return out

async def team10(x,side,dbfn,c,u,free=False):
    check(x.get('gid') and side in (0,1),'Команда пока не привязана')
    data,_=await fetch9('games/'+str(x['gid']),30)
    check(data,'Нет данных команды')
    team=data['game'][('homeTeam','awayTeam')[side]]
    prev,_=await fetch9('games/list',900,Team=team['id'],Ended='true',Order=-1,Limit=10)
    games=[];form=[];split={'home':[0,0,0,0],'away':[0,0,0,0]}
    for g in prev or []:
        a,b=g.get('homeResult'),g.get('awayResult')
        if a is None or b is None:continue
        home=g['homeTeam']['id']==team['id']
        if not home and g['awayTeam']['id']!=team['id']:continue
        gf,ga=(a,b) if home else (b,a)
        f=split['home' if home else 'away'];f[0]+=1;f[1]+=gf>ga;f[2]+=gf;f[3]+=ga
        form.append('В' if gf>ga else 'Н' if gf==ga else 'П')
        games.append([g['dateUtc'],g['homeTeam']['name'],a,b,g['awayTeam']['name']])
    future=[[v['t'],v['h'],v['a']] for v in feed.line() if v['s']=='NotStarted' and x['h' if not side else 'a'] in (v['h'],v['a'])]
    net=count=0
    with closing(dbfn()) as db:
        for stake,pay,raw in db.execute('SELECT stake,pay,legs FROM sp_slip WHERE c=? AND u=? AND pay IS NOT NULL AND json_array_length(legs)=1 AND (w<0)=?',(c,u,int(free))):
            if x['h' if not side else 'a'] in json.loads(raw)[0]['title'].split(' — '):net+=pay-stake;count+=1
    return dict(name=team['name'],games=games[:10],form=form[:10],split=split,upcoming=future,net=net,count=count)


def ticker10(connect,c,u,ids):
    with closing(connect()) as db:
        active={l['id']:l for raw, in db.execute('SELECT legs FROM sp_slip WHERE c=? AND u=? AND w=? AND pay IS NULL',(c,u,week(time.time()))) for l in json.loads(raw) if 'r' not in l}
    return [dict(id=i,h=x['h'],a=x['a'],s=x['s'],score=x['score'],minute=x['sec']//60,t=x['t'],fresh=x['s']!='Live' or time.time()-x['seen']<25,
        note=read10(active[i],time.time()).get('hint','') if i in active else '') for i in ids if type(i)==int and (x:=feed.events.get(i))]
def minute10(e):return str(e.get('elapsed') or 0)+('+'+str(e['extra']) if e.get('extra') else '')+'′ '
def header10(g,end):
    return ('🏁 ' if end else '⚽ ')+g['homeTeam']['name']+' '+str(g.get('homeResult') or 0)+':'+str(g.get('awayResult') or 0)+' '+g['awayTeam']['name']
def dispatch10(db,g,i,events):
    end=g.get('statusName','').startswith('Finished')
    for c,u,raw,kinds in db.execute('SELECT c,u,seen,kinds FROM sp_person10 WHERE i=?',(i,)).fetchall():
        seen=set(json.loads(raw));filters=json.loads(kinds);lines=[]
        if 'start' not in seen and (g.get('elapsed') or 0)>0:
            seen.add('start')
            if 'start' in filters and not end:lines.append('Матч начался')
        for e in events:
            if e['id'] in seen:continue
            seen.add(e['id'])
            kind='sub' if e.get('type')==3 else 'card' if 'card' in (e.get('name') or '').lower() else 'goal' if re.search('goal|penalty|var',e.get('name') or '',re.I) else ''
            if kind in filters:lines.append(minute10(e)+event9(e))
        if end and 'end' in filters:lines.append('Матч завершён')
        if lines:db.execute('INSERT INTO sp_dm10(u,body) VALUES(?,?)',(u,header10(g,end)+'\n'+'\n'.join(lines[-8:])))
        if end:db.execute('DELETE FROM sp_person10 WHERE c=? AND u=? AND i=?',(c,u,i))
        else:db.execute('UPDATE sp_person10 SET seen=? WHERE c=? AND u=? AND i=?',(json.dumps(list(seen)),c,u,i))


