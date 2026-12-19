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
    if old and old['stamp']==stamp and series:series=series[:-1]+[px]
    else:series=(series+[px])[-61:]
    if code not in COINS:
        hist=bars.setdefault(code,{})
        bucket=stamp//300*300
        o,h,l,_=hist.get(bucket,[px]*4)
        hist[bucket]=[o,max(h,px),min(l,px),px]
        if len(hist)>180:del hist[min(hist)]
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
            await asyncio.sleep(45)

def available(q,now):
    return bool(q and now-q['seen']<300 and -120<=now-q['stamp']<=(150 if q['source'].startswith('Kraken') else 1800))

COINS=dict(x.split(':') for x in """BTC:Bitcoin ETH:Ethereum SOL:Solana XRP:XRP DOGE:Dogecoin ADA:Cardano LTC:Litecoin LINK:Chainlink AVAX:Avalanche DOT:Polkadot BCH:Bitcoin_Cash UNI:Uniswap ATOM:Cosmos XLM:Stellar AAVE:Aave NEAR:Near SUI:Sui TRX:Tron ETC:Ethereum_Classic ALGO:Algorand FIL:Filecoin ICP:Internet_Computer INJ:Injective OP:Optimism ARB:Arbitrum HBAR:Hedera TON:Toncoin XTZ:Tezos WIF:Dogwifhat APT:Aptos""".split())
BOOK.update({k:('Крипто',n.replace('_',' ')) for k,n in COINS.items()})
bars={}
def unit(k):return 100000000 if k in COINS else 1

def candle(k,t,values):
    if not fx or time.time()-fx[2]>86400 or k not in COINS:return
    points=[int((Decimal(str(x))*fx[0]*100).to_integral_value()) for x in values]
    if min(points)<=0:return
    hist=bars.setdefault(k,{})
    hist[t]=points
    if len(hist)>180:del hist[min(hist)]
    if t==max(hist):
        publish(k,values[-1],t,'Kraken · USD × ЦБ '+str(fx[0]),fx[0])

async def crypto():
    while not fx:await asyncio.sleep(2)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
        while True:
            try:
                async with session.ws_connect('wss://ws.kraken.com/v2',heartbeat=20,receive_timeout=40) as ws:
                    for k in COINS:
                        await ws.send_json(dict(method='subscribe',params=dict(channel='ohlc',interval=1,snapshot=True,symbol=[k+'/USD'])))
                    async for msg in ws:
                        if msg.type!=aiohttp.WSMsgType.TEXT:break
                        d=msg.json()
                        if d.get('channel')!='ohlc':continue
                        for z in d['data']:
                            t=int(datetime.fromisoformat(z['interval_begin'].replace('Z','+00:00')).timestamp())
                            candle(z['symbol'].split('/')[0],t,[z[key] for key in ('open','high','low','close')])
            except Exception as err:print('KrakenWS',type(err).__name__,flush=True)
            await asyncio.sleep(12)

async def history():
    while not fx:await asyncio.sleep(2)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=9)) as session:
        while True:
            for k in COINS:
                try:
                    if len(bars.get(k,{}))<60 or not available(cache.get(k),time.time()):
                        async with session.get('https://api.kraken.com/0/public/OHLC',params={'pair':k+'USD','interval':1}) as r:
                            d=await r.json()
                            for key,items in d.get('result',{}).items():
                                if key=='last':continue
                                for t,o,h,l,c,*_ in items[-120:]:
                                    if t not in bars.get(k,{}) or t>max(bars.get(k,{}) or [0]):candle(k,t,[o,h,l,c])
                except Exception as err:print('KrakenREST',k,type(err).__name__,flush=True)
                await asyncio.sleep(1.3)
            print('CryptoFeed',len(bars),sum(available(cache.get(k),time.time()) for k in COINS),sorted(set(COINS)-bars.keys()),flush=True)
            await asyncio.sleep(15)

def snapshot(now):
    return {k:dict(**q,name=BOOK[k][1],cat=BOOK[k][0],unit=unit(k),tradable=available(q,now) and BOOK[k][0]!='Фьючерсы') for k,q in cache.copy().items()}

def worth(a,quotes):
    total=profit=0
    for k,p in a['positions'].items():
        v=quotes.get(k)
        if not v or v['px'] is None:return None,None
        val=p['q']*v['px']//(100*unit(k))
        total+=val;profit+=val-p['cost']
    return total,profit+a['realized']

def execute(db,c,u,a,code,q,side,px,now):
    p=a['positions'].get(code)
    div=unit(code)*100
    if side=='buy':
        cost=(q*px+div-1)//div
        check(cost<=bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u),'Недостаточно в кошельке')
        p=a['positions'].setdefault(code,dict(q=0,cost=0,contract=''))
        check(p['q']+q<=9007199254740991,'Превышена точность количества')
        p['cost']+=cost;p['q']+=q
        credit=-cost;label='Покупка'
    else:
        check(side=='close' and p and q<=p['q'],'Недостаточно в портфеле')
        cost=p['cost']*q//p['q']
        credit=q*px//div
        check(credit>0,'Сумма меньше 1 ₽')
        a['realized']+=credit-cost
        p['cost']-=cost;p['q']-=q
        if not p['q']:del a['positions'][code]
        label='Продажа'
    bank.log(db,c,u,now,'stocks',abs(credit),credit,f'Биржа · {label} {code} × {q/unit(code):g}')
    a['history']=[dict(code=code,q=q,px=px,label=label,t=now,amount=credit)]+a['history'][:99]
    if side=='close':
        a['orders']=[o for o in a['orders'] if o['code']!=code or o['kind']=='limit' or o['q']<=p['q']]

def save(db,c,u,a):
    a['rev']+=1
    db.execute('INSERT OR REPLACE INTO stock_real VALUES(?,?,?)',(c,u,json.dumps(a)))

def sweep(connect):
    with closing(connect()) as db,db:
        ids=db.execute("SELECT c,u FROM stock_real WHERE body LIKE '%\"orders\": [{%'").fetchall()
        if not ids:return
        db.execute('BEGIN IMMEDIATE')
        now=int(time.time())
        for c,u in ids:
            row=db.execute('SELECT body FROM stock_real WHERE c=? AND u=?',(c,u)).fetchone()
            if not row:continue
            a=json.loads(row[0])
            for o in a.get('orders',[])[:]:
                if o not in a['orders']:continue
                k=o['code'];v=cache.get(k)
                if not available(v,now) or BOOK[k][0]=='Фьючерсы':continue
                px=v['px']
                if not (px>=o['target'] if o['kind']=='take' else px<=o['target']):continue
                a['orders'].remove(o)
                try:execute(db,c,u,a,k,o['q'],'buy' if o['kind']=='limit' else 'close',px,now)
                except ValueError as err:
                    a['history']=[dict(code=k,q=o['q'],px=px,label='Отмена · '+str(err),t=now,amount=0)]+a['history'][:99]
                save(db,c,u,a)

async def worker(connect):
    while True:
        try:await asyncio.to_thread(sweep,connect)
        except Exception as e:print('StockOrders',type(e).__name__,flush=True)
        await asyncio.sleep(2)

def account(db,c,u,n,b,now):
    bank.ensure(db,c,u,n)
    bank.daily(db,c,u,now)
    row=db.execute('SELECT body FROM stock_real WHERE c=? AND u=?',(c,u)).fetchone()
    a=json.loads(row[0]) if row else dict(positions={},rev=0,history=[],realized=0)
    a.setdefault('orders',[])
    quotes=snapshot(now)
    for k,p in a['positions'].items():
        if k not in quotes:
            quotes[k]=dict(name=BOOK[k][1],cat=BOOK[k][0],unit=unit(k),tradable=False,series=[],px=None,source='Нет свежей цены',stamp=0,contract=p['contract'])
    op=b.get('op','view')
    if op!='view':
        check(b.get('rev')==a['rev'],'Портфель изменился. Обнови данные')
        if op=='cancel':
            a['orders']=[o for o in a['orders'] if o['id']!=b.get('id')]
        else:
            code=b.get('code');q=b.get('q')
            check(type(code)==str and code in quotes and type(q)==int and 0<q<=9007199254740991,'Проверь количество')
            v=quotes[code];px=v['px']
            check(v['cat']!='Фьючерсы' and px,'Только наблюдение')
            if op in ('limit','stop','take'):
                target=b.get('target')
                check(type(target)==int and 0<target<10**11 and (target>px if op=='take' else target<px),'Проверь цену срабатывания')
                check(len(a['orders'])<30,'Уже 30 заявок')
                if op!='limit':check(q<=a['positions'].get(code,{}).get('q',0),'Недостаточно в портфеле')
                else:check(q*target<=100*unit(code)*bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u),'Недостаточно средств')
                a['orders'].append(dict(id=a['rev']+1,code=code,q=q,target=target,kind=op))
            else:
                check(v['tradable'],'Нет свежей цены')
                check(b.get('px')==px and b.get('contract')==v['contract'],'Цена изменилась. Подтверди заново')
                execute(db,c,u,a,code,q,op,px,now)
        save(db,c,u,a)
    ranking=[]
    for name,raw in db.execute('SELECT n,body FROM stock_real JOIN b11_user USING(c,u) WHERE c=?',(c,)):
        state=json.loads(raw)
        gain=worth(state,quotes)[1]
        if gain is not None and state['history']:ranking.append(dict(name=name,gain=gain))
    cash=bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u)
    savings=bank.first(db,'SELECT amount FROM vault_save WHERE c=? AND u=?',c,u)
    peer=bank.first(db,"SELECT coalesce(sum(CASE WHEN lender=? THEN owed ELSE -owed END),0) FROM peer12 WHERE c=? AND status='live' AND (lender=? OR borrower=?)",u,c,u,u)
    debt=(bank.loan(db,c,u,now) or {}).get('owed',0)
    return dict(a,cash=cash,quotes=quotes,now=now,ranking=sorted(ranking,key=lambda r:-r['gain']),savings=savings,peer=peer,debt=debt)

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
            if b.get('op')=='chart':
                auth(b['auth'])
                k=b['code']
                check(k in BOOK,'Проверь инструмент')
                result=dict(bars=sorted(bars.get(k,{}).items()))
            else:result=await asyncio.to_thread(run,b)
            return web.json_response(result,headers={'Cache-Control':'no-store'})
        except (ValueError,TypeError,KeyError) as e:
            return web.json_response(dict(error=str(e) if isinstance(e,ValueError) else 'Открой биржу заново'),status=400)
    async def feed(app):
        tasks=[asyncio.create_task(job) for job in (refresh(),crypto(),history(),worker(connect))]
        yield
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
    async def stream(request):
        ws=web.WebSocketResponse(heartbeat=25)
        await ws.prepare(request)
        try:
            raw=await ws.receive_json(timeout=8)
            auth(raw['auth'])
            last={}
            while not ws.closed:
                updates={}
                for k,v in snapshot(time.time()).items():
                    mark=(v['stamp'],v['px'],v['tradable'])
                    if last.get(k)!=mark:
                        updates[k]=v
                        last[k]=mark
                if updates:await ws.send_json(dict(quotes=updates,bars={k:max(bars[k].items()) for k in updates if bars.get(k)}))
                try:
                    msg=await ws.receive(timeout=1)
                    if msg.type!=aiohttp.WSMsgType.TEXT:break
                except asyncio.TimeoutError:pass
        except (ValueError,TypeError,KeyError,ConnectionError,asyncio.TimeoutError):pass
        finally:await ws.close()
        return ws
    app.router.add_get('/stock-stream',stream)
    app.cleanup_ctx.append(feed)
    app.router.add_post('/stocks-api',api)
