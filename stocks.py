"""Group paper exchange. Integer rubles, isolated accounts and synthetic prices."""
import asyncio, json, secrets, time
from hashlib import blake2b
from functools import lru_cache
from contextlib import closing
from aiohttp import web

START=1_000_000
BOOK={}
for category,rows in {
 'Россия':'SBER:Сбербанк:310 GAZP:Газпром:140 LKOH:Лукойл:6400 YDEX:Яндекс:4700 T:Т-Технологии:3200 ROSN:Роснефть:510 PLZL:Полюс:2300 NVTK:Новатэк:1150 GMKN:Норникель:155 VTBR:ВТБ:85 MGNT:Магнит:3600 MOEX:Мосбиржа:185 CHMF:Северсталь:1250 MTSS:МТС:220 ALRS:Алроса:55',
 'Мир':'AAPL:Apple:21000 MSFT:Microsoft:41000 NVDA:Nvidia:16500 AMZN:Amazon:19500 TSLA:Tesla:33000 GOOGL:Alphabet:17700 META:Meta:58000 NFLX:Netflix:9400 JPM:JPMorgan:24000 KO:Coca-Cola:6300 BABA:Alibaba:11500 TSM:TSMC:21200 TM:Toyota:15000 SAP:SAP:23400 ASML:ASML:76000',
 'Фьючерсы':'RI:Индекс_РТС:11400 MX:Индекс_Мосбиржи:3100 Si:Доллар_/_рубль:9000 BR:Нефть_Brent:6400 GD:Золото:31000 NG:Газ:3300 ES:S&P_500:5900 NQ:Nasdaq_100:21000',
 'Фонды':'SPY:S&P_500:52000 QQQ:Nasdaq_100:43000 GLD:Золото:26000 VTI:США:25000 EEM:Развивающиеся_рынки:3900'
}.items():
    for row in rows.split():
        code,name,base=row.split(':')
        BOOK[code]=(category,name.replace('_',' '),int(base))

def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS stock_seed(id INTEGER PRIMARY KEY,seed BLOB)')
    db.execute('INSERT OR IGNORE INTO stock_seed VALUES(1,?)',(secrets.token_bytes(32),))
    db.execute('CREATE TABLE IF NOT EXISTS stock_accounts(c INTEGER,u TEXT,body TEXT,PRIMARY KEY(c,u))')

@lru_cache(32768)
def price(seed,code,tick):
    # Independent moving averages at three time scales; the seed survives restarts.
    data=BOOK[code]
    def noise(n):
        raw=blake2b(f'{code}/{n}'.encode(),key=seed,digest_size=4).digest()
        return int.from_bytes(raw,'big')%2001-1000
    shift=sum(weight*sum(noise(tick//step-j) for j in range(12)) for step,weight in [(1,2),(15,4),(240,6)])
    return max(1,round(data[2]*(1+shift/500000)))

def expiry(tick):
    # Friday 18:00 Moscow (15:00 UTC), minutes since Unix epoch.
    return tick+(2340-tick)%10080 if tick%10080!=2340 else tick+10080

def check(ok,msg):
    if not ok:raise ValueError(msg)

def account(db,c,u,b,now):
    tick=now//60
    seed=db.execute('SELECT seed FROM stock_seed WHERE id=1').fetchone()[0]
    row=db.execute('SELECT body FROM stock_accounts WHERE c=? AND u=?',(c,u)).fetchone()
    a=json.loads(row[0]) if row else dict(cash=START,positions={},rev=0,history=[])
    pos=a['positions']
    def record(code,q,px,label,at):
        a['rev']+=1
        a['history']= [dict(code=code,q=q,px=px,label=label,t=at)]+a['history'][:60]
    def close(code,q,at,label):
        p=pos[code]
        px=price(seed,code,at)
        cost=p['cost']*q//p['q']
        a['cash']+=cost+p['sign']*(q*px-cost)
        p['q']-=q;p['cost']-=cost
        if not p['q']:del pos[code]
        record(code,q,px,label,at)
    for code,p in list(pos.items()):
        if p['end'] and tick>=p['end']:close(code,p['q'],p['end'],'Экспирация')
    op=b.get('op','view')
    if op!='view':
        code=b.get('code');q=b.get('q')
        check(type(code)==str and code in BOOK and type(q)==int and 1<=q<=100000,'Проверь инструмент и количество')
        check(b.get('rev')==a['rev'] and b.get('tick')==tick,'Обнови портфель и подтверди новую цену')
        px=price(seed,code,tick)
        future=BOOK[code][0]=='Фьючерсы'
        if op=='close':
            check(code in pos and q<=pos[code]['q'],'Недостаточно в портфеле')
            close(code,q,tick,'Закрытие')
        else:
            check(op=='buy' or (future and op=='short'),'Недоступная операция')
            sign=-1 if op=='short' else 1
            check(q*px<=a['cash'],'Недостаточно игровых рублей')
            p=pos.setdefault(code,dict(q=0,cost=0,sign=sign,end=expiry(tick) if future else 0))
            check(p['sign']==sign,'Сначала закрой текущую позицию')
            a['cash']-=q*px;p['cost']+=q*px;p['q']+=q
            record(code,q,px,'Шорт' if sign<0 else 'Покупка',tick)
    body=json.dumps(a,ensure_ascii=False)
    if not row or body!=row[0]:db.execute('INSERT OR REPLACE INTO stock_accounts VALUES(?,?,?)',(c,u,body))
    quotes={k:dict(cat=v[0],name=v[1],series=[price(seed,k,j) for j in range(tick-60,tick+1)]) for k,v in BOOK.items()}
    return dict(a,tick=tick,quotes=quotes,end=expiry(tick),start=START)

def install(app,connect,auth):
    def run(b):
        key,u,_,_=auth(b['auth'])
        with closing(connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            room=db.execute('SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()
            check(room,'Открой /stocks из группы')
            return account(db,room[0],u,b,int(time.time()))
    async def api(request):
        try:
            b=await request.json()
            check(type(b)==dict and type(b.get('auth'))==str,'Открой /stocks из группы')
            result=await asyncio.to_thread(run,b)
            return web.json_response(result,headers={'Cache-Control':'no-store'})
        except (ValueError,TypeError,KeyError) as e:
            return web.json_response(dict(error=str(e) if isinstance(e,ValueError) else 'Открой биржу заново'),status=400)
    app.router.add_post('/stocks-api',api)
