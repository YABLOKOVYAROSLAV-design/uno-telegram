"""Market data and virtual trades debited from the club wallet."""
import asyncio,json,time
from contextlib import closing
from aiohttp import web

BOOK={}
for category,rows in {
 'Россия':'SBER:Сбербанк GAZP:Газпром LKOH:Лукойл YDEX:Яндекс T:Т-Технологии ROSN:Роснефть PLZL:Полюс NVTK:Новатэк GMKN:Норникель VTBR:ВТБ MGNT:Магнит MOEX:Мосбиржа CHMF:Северсталь MTSS:МТС ALRS:Алроса',
 'Мир':'AAPL:Apple MSFT:Microsoft NVDA:Nvidia AMZN:Amazon TSLA:Tesla GOOGL:Alphabet META:Meta NFLX:Netflix JPM:JPMorgan KO:Coca-Cola BABA:Alibaba TSM:TSMC TM:Toyota SAP:SAP ASML:ASML',
 'Фьючерсы':'RI:Индекс_РТС MX:Индекс_Мосбиржи Si:Доллар_/_рубль BR:Нефть_Brent GD:Золото NG:Газ ES:S&P_500 NQ:Nasdaq_100',
 'Фонды':'SPY:S&P_500 QQQ:Nasdaq_100 GLD:Золото VTI:США EEM:Развивающиеся_рынки'
}.items():
    for row in rows.split():
        code,name=row.split(':')
        BOOK[code]=(category,name.replace('_',' '))

import bank,aiohttp
from decimal import Decimal
from datetime import datetime,timezone,timedelta
from xml.etree import ElementTree
MSK=timezone(timedelta(hours=3))
US={'BR':'BZ=F','GD':'GC=F','NG':'NG=F','ES':'ES=F','NQ':'NQ=F'}
RU={'RI':'RTS','MX':'MIX','Si':'Si'}
cache={}
fx=None
def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS stock_real(c INTEGER,u TEXT,body TEXT,PRIMARY KEY(c,u))')

def check(ok,msg):
    if not ok:raise ValueError(msg)

def publish(code,value,stamp,src,rate=1,contract=''):
    now=int(time.time())
    px=int((Decimal(str(value))*Decimal(str(rate))*100).to_integral_value())
    if not (0<px<10**11 and now-7*86400<stamp<=now+120):return
    old=cache.get(code)
    if old and stamp<old['stamp']:return
    series=old['series'] if old and old['contract']==contract else []
    if not old or old['stamp']!=stamp or old['px']!=px:series=(series+[px])[-61:]
    cache[code]=dict(px=px,stamp=stamp,source=src,contract=contract,series=series,seen=now)

def rows(data,key):
    return [dict(zip(data[key]['columns'],r)) for r in data[key]['data']]

import ssl
moex_context=None
async def moex_data(session,url):
    global moex_context
    async def read(context):
        async with session.get(url,ssl=context,allow_redirects=False) as r:
            r.raise_for_status()
            return await r.json(content_type=None)
    try:return await read(moex_context or True)
    except aiohttp.ClientConnectorCertificateError:
        # Restrict the extra authority to ISS requests. Fetch via normal Web PKI.
        ctx=ssl.create_default_context()
        async with session.get('https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt') as r:
            r.raise_for_status()
            pem=(await r.read()).decode('ascii').strip()
            if pem.count('BEGIN CERTIFICATE')!=1:raise ValueError('root')
            ctx.load_verify_locations(cadata=pem)
        data=await read(ctx)
        moex_context=ctx
        return data

async def moex(session,fut):
    path='futures/markets/forts/boards/RFUD' if fut else 'stock/markets/shares/boards/TQBR'
    data=await moex_data(session,'https://iss.moex.com/iss/engines/'+path+'/securities.json?iss.meta=off')
    meta={v['SECID']:v for v in rows(data,'securities')}
    choices={}
    for v in rows(data,'marketdata'):
        k=v['SECID'];m=meta.get(k,{})
        if fut:
            asset=m.get('ASSETCODE')
            sym=next((x for x,a in RU.items() if asset==a),None)
            if not sym or str(m.get('LASTTRADEDATE') or '')<=datetime.now(MSK).date().isoformat():continue
        elif k in BOOK and BOOK[k][0]=='Россия':sym=k
        else:continue
        p=v.get('LAST')
        stamp=v.get('SYSTIME')
        if not p and m.get('PREVPRICE') and m.get('PREVDATE'):
            publish(sym,m['PREVPRICE'],int(datetime.fromisoformat(m['PREVDATE']).replace(tzinfo=MSK).timestamp()),'MOEX · предыдущее закрытие',contract=k if fut else '')
            continue
        if not p or not stamp:continue
        when=datetime.fromisoformat(stamp).replace(tzinfo=MSK)
        if v.get('TIME') and len(v['TIME'])==8:
            clock=datetime.strptime(v['TIME'],'%H:%M:%S').time()
            when=datetime.combine(when.date(),clock,MSK)
        if sym not in choices or (v.get('VOLTODAY') or 0)>choices[sym][0]:
            choices[sym]=(v.get('VOLTODAY') or 0,p,int(when.timestamp()),k)
    for sym,(_,p,t,k) in choices.items():publish(sym,p,t,'MOEX ISS',contract=k if fut else '')

async def dollar(session):
    global fx
    async with session.get('https://www.cbr.ru/scripts/XML_daily.asp') as r:
        r.raise_for_status()
        root=ElementTree.fromstring(await r.read())
        day=datetime.strptime(root.attrib['Date'],'%d.%m.%Y').replace(tzinfo=MSK)
        if abs(time.time()-day.timestamp())>8*86400:return
        v=root.find("./Valute[CharCode='USD']")
        fx=(Decimal(v.findtext('Value').replace(',','.'))/int(v.findtext('Nominal')),root.attrib['Date'],time.time())

async def foreign(session,code):
    symbol=US.get(code,code)
    async with session.get('https://query1.finance.yahoo.com/v8/finance/chart/'+symbol+'?interval=5m&range=1d') as r:
        r.raise_for_status()
        data=(await r.json(content_type=None))['chart']['result'][0]
    m=data['meta']
    if m['symbol']!=symbol or m['currency']!='USD' or not fx or time.time()-fx[2]>86400:return
    src='Yahoo Finance · ЦБ РФ '+fx[1]+' · $1 = '+str(fx[0])+' ₽'
    if code not in cache:
        for t,p in zip(data.get('timestamp') or [],data['indicators']['quote'][0].get('close') or []):
            if p and t<m['regularMarketTime']:publish(code,p,t,src,fx[0],symbol if code in US else '')
    publish(code,m['regularMarketPrice'],m['regularMarketTime'],src,fx[0],symbol if code in US else '')

async def refresh():
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),headers={'User-Agent':'P28 paper exchange/1.0'}) as session:
        while True:
            errors=set()
            async def get(fn,*args):
                try:await fn(session,*args)
                except Exception as e:errors.add(fn.__name__+' '+str(getattr(e,'status',type(e).__name__)))
            await asyncio.gather(get(moex,False),get(moex,True),get(dollar) if not fx or time.time()-fx[2]>3600 else asyncio.sleep(0))
            if fx:
                for k,v in BOOK.items():
                    if v[0] in ('Мир','Фонды') or k in US:
                        await get(foreign,k)
                        await asyncio.sleep(.2)
            print('StockFeed',list(sorted(set(BOOK)-set(cache))),len(cache),sum(available(q,time.time()) for q in cache.values()),'FX',bool(fx),sorted(errors),flush=True)
            await asyncio.sleep(90)

def available(q,now):
    return bool(q and now-q['seen']<300 and -120<=now-q['stamp']<=1800)

def account(db,c,u,n,b,now):
    bank.ensure(db,c,u,n)
    bank.daily(db,c,u,now)
    cash=bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u)
    row=db.execute('SELECT body FROM stock_real WHERE c=? AND u=?',(c,u)).fetchone()
    a=json.loads(row[0]) if row else dict(positions={},rev=0,history=[],realized=0)
    pos=a['positions']
    snap=cache.copy()
    quotes={k:dict(**q,name=BOOK[k][1],cat=BOOK[k][0],tradable=available(q,now) and BOOK[k][0]!='Фьючерсы') for k,q in snap.items()}
    for k,p in pos.items():
        if k not in quotes or p['contract']!=quotes[k]['contract']:
            quotes[k]=dict(name=BOOK[k][1],cat=BOOK[k][0],tradable=False,series=[],px=None,source='Нет свежей цены',stamp=0,contract=p['contract'])
    op=b.get('op','view')
    if op!='view':
        code=b.get('code');q=b.get('q')
        check(type(code)==str and code in quotes and type(q)==int and q>0,'Проверь инструмент и количество')
        v=quotes[code];px=v['px']
        check(v['tradable'],'Торги приостановлены · нет свежей цены')
        check(b.get('rev')==a['rev'] and b.get('px')==px and b.get('contract')==v['contract'],'Цена или портфель изменились. Подтверди заново')
        p=pos.get(code)
        if op=='close':
            check(p and q<=p['q'],'Недостаточно в портфеле')
            cost=p['cost']*q//p['q']
            credit=q*px//100
            a['realized']+=credit-cost
            p['cost']-=cost;p['q']-=q
            if not p['q']:del pos[code]
            label='Продажа'
        else:
            check(op=='buy','Неизвестная операция')
            cost=(q*px+99)//100
            check(cost<=cash,'Недостаточно в кошельке')
            p=pos.setdefault(code,dict(q=0,cost=0,contract=v['contract']))
            p['cost']+=cost;p['q']+=q
            credit=-cost;label='Покупка'
        bank.log(db,c,u,now,'stocks',abs(credit),credit,f'Биржа · {label} {code} × {q}')
        cash+=credit
        a['rev']+=1
        a['history']=[dict(code=code,q=q,px=px,label=label,t=now,amount=credit)]+a['history'][:99]
        db.execute('INSERT OR REPLACE INTO stock_real VALUES(?,?,?)',(c,u,json.dumps(a)))
    return dict(a,cash=cash,quotes=quotes,now=now)

def install(app,connect,auth):
    def run(b):
        key,u,name,_=auth(b['auth'])
        with closing(connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            room=db.execute('SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()
            check(room,'Открой /stocks из группы')
            return account(db,room[0],u,name,b,int(time.time()))
    async def api(request):
        try:
            b=await request.json()
            check(type(b)==dict and type(b.get('auth'))==str,'Открой /stocks из группы')
            result=await asyncio.to_thread(run,b)
            return web.json_response(result,headers={'Cache-Control':'no-store'})
        except (ValueError,TypeError,KeyError) as e:
            return web.json_response(dict(error=str(e) if isinstance(e,ValueError) else 'Открой биржу заново'),status=400)
    async def feed(app):
        task=asyncio.create_task(refresh())
        yield
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
    app.cleanup_ctx.append(feed)
    app.router.add_post('/stocks-api',api)
