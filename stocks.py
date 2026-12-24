"""P28 Invest: a broker-style account on real market data, paid in club rubles.

Money on the account is kept in minor units (kopecks or US cents). Prices are kept
as integers scaled by SCALE per one currency unit. An order never fills at the
price the player saw: it fills at the first trade printed after the order was
placed, so delayed public data gives no advantage.
"""
import asyncio, json, math, os, ssl, time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from xml.etree import ElementTree

import aiohttp
from aiohttp import web

import bank

MSK = timezone(timedelta(hours=3))
SCALE = 10**6                       # price units per 1 ruble or 1 dollar
FEE_BP = 5                          # broker commission, 0.05%
FX_BP = 50                          # currency conversion spread, 0.5%
NDFL = int(os.environ.get('INVEST_NDFL', '13'))   # percent, 0 turns the tax off
CAP_RUB = 500_000                   # an order may always be this big (rubles)
CAP_SHARE = 1                       # or 1% of today's turnover, whichever is larger
FRESH = 300                         # a feed silent this long stops filling orders
MAX_ORDERS = 50
CRYPTO_UNIT = 10**8

CATS = {'ru': 'Акции РФ', 'us': 'Акции США', 'fund': 'Фонды', 'bond': 'Облигации', 'fx': 'Валюта и металлы', 'crypto': 'Крипто'}

US_STOCKS = """AAPL MSFT NVDA AMZN GOOGL META BRK-B AVGO TSLA LLY JPM V UNH XOM MA JNJ PG HD COST ABBV WMT NFLX MRK KO CVX BAC CRM ORCL
AMD PEP TMO ADBE LIN MCD ACN CSCO ABT WFC DHR TXN PM IBM GE QCOM INTU DIS CAT AMGN VZ ISRG NOW PFE GS UNP CMCSA SPGI AMAT NEE RTX
T LOW HON PGR AXP BKNG UBER COP BLK SYK ELV TJX ETN MS VRTX C BSX LMT SCHW REGN ADP PLD BA MDT MMC CB ADI KLAC DE PANW LRCX MU ANET
SBUX BX GILD CI AMT MDLZ SO TMUS NKE BMY ICE INTC SHW MO DUK ZTS CME CL EQIX PH WM CVS SNPS ABNB MCK ITW PYPL CDNS TT USB APH EOG CMG
NOC GD PNC TDG MSI ECL CEG ORLY BDX FDX MMM HCA CSX TGT CTAS AON MAR WELL EMR SLB AJG PSX CARR MPC FCX APD NSC ROP NXPI GM AFL HLT
TFC ADSK PCAR COF SRE OKE AEP TRV WMB DLR CPRT FTNT AZO PSA JCI MET O GWW SPG ALL KMB ROST BK AMP CCI PAYX URI KMI MSCI TEL LHX D AIG
KDP PRU FAST FICO CMI DHI OXY HUM EW IQV PCG F VLO PWR CTVA MCHP LEN ODFL ACGL RSG GIS NUE KR CNC AME IR SYY EXC MNST COR KVUE YUM
GEHC EA OTIS IT A CTSH VRSK BKR LULU XEL HPQ RMD MLM VMC DD DOW ED IDXX GLW EFX FANG HIG CBRE EXR XYL GRMN NDAQ VICI DAL MTB TRGP
WTW HSY AVB IRM EIX ROK CSGP WEC FITB PPG KHC ETR LYB TSCO ON CHTR EBAY RJF ADM GPN DXCM WAB MTD HPE BRO AWK NVR TTWO KEYS FTV STT
DOV PHM CAH EQR TYL HAL BR SBAC DTE CHD TROW GDDY STE PPL WST CPAY AXON DECK HUBB ES ZBH RF ATO VTR IFF FE CINF WY BIIB HBAN NTAP
SYF CDW WDC STX K PTC LDOS MKC PKG INVH ULTA CMS CNP BAX TER CLX ESS MAA ZBRA DRI WRB LH BBY FSLR STLD OMC CFG NRG HOLX COO SMCI
WAT LUV PFG TSN EXPE IP DGX ARE CTRA BALL FDS MOH NTRS J EXPD SNA GPC UAL KEY AVY TXT MAS LYV PODD IEX L DPZ EG BG VRSN JBHT CF
NI KIM SWKS LNT DLTR UDR AKAM POOL TRMB EVRG NDSN JBL CPT DOC SWK VTRS ROL APTV FFIV ALB EPAM TPR JKHY KMX REG HST CAG SJM EMN
BXP JNPR INCY CHRW UHS ALLE TECH CTLT AIZ NWSA DAY BEN LKQ HII AOS IPG TAP MKTX CRL PNR SOLV GNRC FRT HRL ENPH PAYC LW HSIC WYNN
MTCH CZR MOS AES FMC BWA HAS IVZ MHK CE QRVO PARA BIO APA DVA FOX NWS PLTR CRWD DDOG ZS TEAM WDAY MRVL MELI ASML ARM SHOP PDD
MDB ADP DASH COIN HOOD RBLX SNOW NET TTD ROKU SPOT SQ DKNG RIVN LCID AFRM U PINS SNAP ZM DOCU OKTA TWLO HUBS SE NIO JD BIDU BABA
TSM TM SAP NVO SONY TCEHY AZN SHEL BP UL HSBC RY TD BHP RIO VALE PBR INFY HDB IBN SAN UBS DEO GSK BUD NVS SNY TTE MUFG""".split()
US_FUNDS = 'SPY QQQ VOO VTI IWM DIA GLD SLV EEM EFA TLT HYG LQD XLF XLE XLK XLV XLY XLI ARKK SMH SOXX VNQ VGK EWJ FXI KWEB IBIT GDX USO'.split()
US = list(dict.fromkeys(US_STOCKS)) + US_FUNDS
CRYPTO = {'BTC': ('Bitcoin', 'XBT/USD'), 'ETH': ('Ethereum', 'ETH/USD'), 'SOL': ('Solana', 'SOL/USD'), 'XRP': ('XRP', 'XRP/USD'),
          'DOGE': ('Dogecoin', 'XDG/USD'), 'ADA': ('Cardano', 'ADA/USD'), 'LTC': ('Litecoin', 'LTC/USD'), 'LINK': ('Chainlink', 'LINK/USD'),
          'AVAX': ('Avalanche', 'AVAX/USD'), 'DOT': ('Polkadot', 'DOT/USD'), 'BCH': ('Bitcoin Cash', 'BCH/USD'), 'UNI': ('Uniswap', 'UNI/USD'),
          'ATOM': ('Cosmos', 'ATOM/USD'), 'XLM': ('Stellar', 'XLM/USD'), 'AAVE': ('Aave', 'AAVE/USD'), 'NEAR': ('Near', 'NEAR/USD'),
          'SUI': ('Sui', 'SUI/USD'), 'TRX': ('Tron', 'TRX/USD'), 'ETC': ('Ethereum Classic', 'ETC/USD'), 'ALGO': ('Algorand', 'ALGO/USD'),
          'FIL': ('Filecoin', 'FIL/USD'), 'ICP': ('Internet Computer', 'ICP/USD'), 'INJ': ('Injective', 'INJ/USD'), 'OP': ('Optimism', 'OP/USD'),
          'ARB': ('Arbitrum', 'ARB/USD'), 'HBAR': ('Hedera', 'HBAR/USD'), 'TON': ('Toncoin', 'TON/USD'), 'XTZ': ('Tezos', 'XTZ/USD'),
          'WIF': ('Dogwifhat', 'WIF/USD'), 'APT': ('Aptos', 'APT/USD')}
FX = {'CNYRUB_TOM': 'Китайский юань', 'HKDRUB_TOM': 'Гонконгский доллар', 'AEDRUB_TOM': 'Дирхам ОАЭ',
      'GLDRUB_TOM': 'Золото, 1 г', 'SLVRUB_TOM': 'Серебро, 1 г', 'PLTRUB_TOM': 'Платина, 1 г', 'PLDRUB_TOM': 'Палладий, 1 г'}
MOEX_BOARDS = {'TQBR': ('stock', 'shares'), 'TQOB': ('stock', 'bonds'), 'TQCB': ('stock', 'bonds'), 'CETS': ('currency', 'selt')}
CORP_BONDS = 300                    # most traded corporate bonds kept in the catalog

INST = {}                           # code -> instrument description
Q = {}                              # code -> latest quote
fx = None                           # (rub per usd Decimal, date string, fetched at)
names = {}                          # US code -> company name from Yahoo
status = dict(errors={}, ok={})


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def now_ts():
    return int(time.time())


def unit(code):
    return CRYPTO_UNIT if INST.get(code, {}).get('kind') == 'crypto' else 1


def to_px(value):
    return int((Decimal(str(value)) * SCALE).to_integral_value())


def money(q, px, code, up):
    """Minor units (kopecks or cents) for q units at px."""
    n, d = q * px * 100, unit(code) * SCALE
    return -(-n // d) if up else n // d


def fee(amount):
    return max(1, -(-amount * FEE_BP // 10000)) if amount > 0 else 0


def rub(amount, cur):
    """Minor units in cur to kopecks."""
    if cur == 'RUB':
        return amount
    return int(Decimal(amount) * fx[0]) if fx else 0


def fx_fresh(now):
    return bool(fx and 0 <= now - fx[2] < 3 * 86400)


def fresh(q, now):
    return bool(q and q.get('tradable', False) and
                0 <= now - q.get('seen', 0) < FRESH and
                0 < q.get('t', 0) <= now)


# ---------------------------------------------------------------- schema

def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS stock_real(c INTEGER,u TEXT,body TEXT,PRIMARY KEY(c,u));
    CREATE TABLE IF NOT EXISTS inv_acct(c INTEGER,u TEXT,rub INTEGER NOT NULL DEFAULT 0 CHECK(rub>=0),usd INTEGER NOT NULL DEFAULT 0 CHECK(usd>=0),
        rub_hold INTEGER NOT NULL DEFAULT 0 CHECK(rub_hold>=0),usd_hold INTEGER NOT NULL DEFAULT 0 CHECK(usd_hold>=0),
        tax_base INTEGER NOT NULL DEFAULT 0,deposited INTEGER NOT NULL DEFAULT 0,realized INTEGER NOT NULL DEFAULT 0,
        rev INTEGER NOT NULL DEFAULT 0,opened INTEGER,PRIMARY KEY(c,u),CHECK(rub_hold<=rub AND usd_hold<=usd));
    CREATE TABLE IF NOT EXISTS inv_pos(c INTEGER,u TEXT,code TEXT,q INTEGER NOT NULL CHECK(q>0),cost INTEGER NOT NULL,since INTEGER,PRIMARY KEY(c,u,code));
    CREATE TABLE IF NOT EXISTS inv_order(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,code TEXT,side TEXT,kind TEXT,q INTEGER,target INTEGER,t INTEGER,
        hold INTEGER NOT NULL DEFAULT 0,cur TEXT,status TEXT,fill_px INTEGER,fill_t INTEGER,note TEXT);
    CREATE INDEX IF NOT EXISTS inv_open ON inv_order(status,code);
    CREATE INDEX IF NOT EXISTS inv_mine ON inv_order(c,u,id);
    CREATE TABLE IF NOT EXISTS inv_tx(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,t INTEGER,kind TEXT,code TEXT,q INTEGER,px INTEGER,amount INTEGER,fee INTEGER,cur TEXT,label TEXT);
    CREATE INDEX IF NOT EXISTS inv_tx_u ON inv_tx(c,u,id);
    CREATE TABLE IF NOT EXISTS inv_event(c INTEGER,u TEXT,key TEXT,PRIMARY KEY(c,u,key));
    CREATE TABLE IF NOT EXISTS bench22(c INTEGER,u TEXT,day TEXT,idx REAL,capital INTEGER,dep INTEGER,PRIMARY KEY(c,u,day));
    CREATE TABLE IF NOT EXISTS club_snap22(c INTEGER,u TEXT,d TEXT,value INTEGER,PRIMARY KEY(c,u,d));
    CREATE TABLE IF NOT EXISTS inv_snap(c INTEGER,u TEXT,d TEXT,value INTEGER,PRIMARY KEY(c,u,d));
    CREATE TABLE IF NOT EXISTS inv_pool(c INTEGER PRIMARY KEY,kop INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS inv_names(code TEXT PRIMARY KEY,name TEXT);
    """)
    names.update(dict(db.execute('SELECT code,name FROM inv_names')))


def acct(db, c, u):
    db.execute('INSERT OR IGNORE INTO inv_acct(c,u,opened) VALUES(?,?,?)', (c, u, now_ts()))
    cols = ('rub', 'usd', 'rub_hold', 'usd_hold', 'tax_base', 'deposited', 'realized', 'rev')
    return dict(zip(cols, db.execute('SELECT ' + ','.join(cols) + ' FROM inv_acct WHERE c=? AND u=?', (c, u)).fetchone()))


def positions(db, c, u):
    return {k: dict(q=q, cost=cost, since=since) for k, q, cost, since in
            db.execute('SELECT code,q,cost,since FROM inv_pos WHERE c=? AND u=?', (c, u))}


def locked(db, c, u, code):
    return bank.first(db, "SELECT coalesce(sum(q),0) FROM inv_order WHERE c=? AND u=? AND code=? AND side='sell' AND status='open'", c, u, code)


def tx(db, c, u, t, kind, code, q, px, amount, fee_, cur, label):
    db.execute('INSERT INTO inv_tx(c,u,t,kind,code,q,px,amount,fee,cur,label) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
               (c, u, t, kind, code, q, px, amount, fee_, cur, label))


def to_pool(db, c, u, t, kop, label):
    """Commissions and taxes in kopecks; whole rubles go to the club fund."""
    if kop <= 0:
        return
    db.execute('INSERT INTO inv_pool VALUES(?,?) ON CONFLICT(c) DO UPDATE SET kop=kop+excluded.kop', (c, kop))
    whole = bank.first(db, 'SELECT kop FROM inv_pool WHERE c=?', c) // 100
    if whole:
        db.execute('UPDATE inv_pool SET kop=kop-? WHERE c=?', (whole * 100, c))
        bank.to_fund(db, c, u, t, 'invest', whole, label)


def mark(q):
    """Price to value a position: last trade, else the previous close."""
    if not q:
        return None
    return q.get('px') or q.get('prev')


def currency32(code):
    return (INST.get(code) or {}).get('cur') or ('USD' if code in US or code in CRYPTO else 'RUB')


def valuation32(pos, usd_cash, now):
    """Never record a performance snapshot using missing prices or missing/stale FX."""
    has_usd=bool(usd_cash or any(currency32(k)=='USD' for k in pos))
    missing=sorted(k for k in pos if not mark(Q.get(k)))
    fx_missing=has_usd and not fx
    fx_stale=has_usd and not fx_fresh(now)
    return dict(complete=not (missing or fx_stale),missing=missing,fx_missing=fx_missing,fx_stale=fx_stale)


def holding_value(code, p):
    """Kopecks for a position at the latest known price, cost basis when there is none."""
    i = INST.get(code)
    q = Q.get(code)
    px = mark(q)
    if not i or not px:
        return rub(p['cost'], currency32(code))
    v = money(p['q'], px + (q.get('nkd') or 0), code, False)
    return rub(v, i['cur'])


def value(db, c, u):
    """Kopecks: cash on both legs plus every position."""
    row = db.execute('SELECT rub,usd FROM inv_acct WHERE c=? AND u=?', (c, u)).fetchone()
    if not row:
        return 0
    total = row[0] + rub(row[1], 'USD')
    for code, p in positions(db, c, u).items():
        total += holding_value(code, p)
    return total


def portfolio(db, c, u):
    """Whole rubles for the club's capital, ranking and wealth tax."""
    try:
        return value(db, c, u) // 100
    except Exception:
        return 0


bank.portfolio = portfolio


# ---------------------------------------------------------------- market data

def publish(code, px, t, prev=None, turnover=0, **extra):
    """Record the latest trade. t is the time of that trade, never the fetch time."""
    now = now_ts()
    if not px or px <= 0 or not 0 < t <= now:
        return
    old = Q.get(code)
    if old and old.get('px') and t < old['t']:
        return
    q = dict(old or {})
    q.update(px=px, t=t, seen=now, tradable=True, prev=prev or q.get('prev'), turnover=turnover or q.get('turnover', 0), **extra)
    Q[code] = q


def quiet(code, prev, **extra):
    """An instrument without a trade today: known, valued at the previous close, not filled."""
    old = dict(Q.get(code, {}))
    q = dict(px=None, t=0, turnover=0)
    q.update(old)
    q.update(seen=now_ts(), tradable=False, prev=prev or old.get('prev'), **extra)
    Q[code] = q


def unavailable(code):
    """Keep the last real price and its timestamps, but stop execution on errors."""
    old = Q.get(code)
    if old:
        Q[code] = dict(old, tradable=False)


def rows(data, key):
    return [dict(zip(data[key]['columns'], r)) for r in data[key]['data']]


CA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'russian_trusted_root_ca.pem')
moex_context = None


async def moex_get(session, path, **params):
    """ISS is signed by the Russian Trusted Root CA (SHA-256 D2:6D:2D:02...:CF:31, kept in the repository).
    It is trusted for ISS requests only, on top of the system roots."""
    global moex_context
    if moex_context is None:
        moex_context = ssl.create_default_context()
        moex_context.load_verify_locations(CA_FILE)
    async with session.get('https://iss.moex.com/iss/' + path, params=dict(params, **{'iss.meta': 'off'}), ssl=moex_context,
                           allow_redirects=False) as r:
        r.raise_for_status()
        return await r.json(content_type=None)


def trade_time(v):
    """Last trade time on the exchange (TIME) on the date of SYSTIME, in Moscow time."""
    sys = v.get('SYSTIME')
    clock = v.get('TIME')
    if not sys or not clock or len(clock) != 8:
        return 0
    when = datetime.fromisoformat(sys).replace(tzinfo=MSK)
    if clock and len(clock) == 8:
        trade = datetime.combine(when.date(), datetime.strptime(clock, '%H:%M:%S').time(), MSK)
        if trade > when + timedelta(minutes=2):
            trade -= timedelta(days=1)
        when = trade
    return int(when.timestamp())


def kind_of(row):
    t = str(row.get('SECTYPE') or '')
    return 'ru' if t in ('1', '2', 'D') else 'fund'


async def moex_board(session, board):
    engine, market = MOEX_BOARDS[board]
    data = await moex_get(session, f'engines/{engine}/markets/{market}/boards/{board}/securities.json')
    meta = {r['SECID']: r for r in rows(data, 'securities')}
    md = rows(data, 'marketdata')
    if board == 'TQCB':
        md = sorted((v for v in md if meta.get(v['SECID'], {}).get('FACEUNIT') == 'SUR'), key=lambda v: -(v.get('VALTODAY') or 0))
        held = set(held_codes())
        md = [v for i, v in enumerate(md) if i < CORP_BONDS or v['SECID'] in held]
    for v in md:
        k = v['SECID']
        m = meta.get(k) or {}
        if m.get('STATUS') not in (None, 'A'):
            continue
        if board == 'CETS':
            if k not in FX:
                continue
            info = dict(code=k, name=FX[k], cat='fx', cur='RUB', lot=1, kind='fx', board=board)
            prev = m.get('PREVPRICE') or v.get('CLOSEPRICE')
            extra = {}
        elif board in ('TQOB', 'TQCB'):
            if m.get('FACEUNIT') != 'SUR' or not m.get('FACEVALUE'):
                continue
            face = Decimal(str(m['FACEVALUE']))
            info = dict(code=k, name=m.get('SHORTNAME') or k, cat='bond', cur='RUB', lot=int(m.get('LOTSIZE') or 1), kind='bond', board=board,
                        face=float(face), coupon=m.get('COUPONVALUE'), next_coupon=m.get('NEXTCOUPON'), mat=m.get('MATDATE'),
                        percent=m.get('COUPONPERCENT'), ofz=board == 'TQOB')
            pct = lambda x: to_px(Decimal(str(x)) * face / 100) if x else None
            prev = pct(m.get('PREVPRICE'))
            extra = dict(nkd=to_px(m.get('ACCRUEDINT') or 0), pct=v.get('LAST') or m.get('PREVPRICE'))
            last = pct(v.get('LAST'))
            INST[k] = info
            stamp = trade_time(v)
            if last and stamp:
                publish(k, last, stamp, prev, v.get('VALTODAY') or 0, **extra)
            else:
                quiet(k, prev, **extra)
            continue
        else:
            cat = kind_of(m)
            info = dict(code=k, name=m.get('SHORTNAME') or k, cat=cat, cur='RUB', lot=int(m.get('LOTSIZE') or 1), kind='share' if cat == 'ru' else 'fund', board=board)
            prev = m.get('PREVPRICE')
            extra = {}
        INST[k] = info
        stamp = trade_time(v)
        if v.get('LAST') and stamp:
            publish(k, to_px(v['LAST']), stamp, to_px(prev) if prev else None, v.get('VALTODAY') or v.get('VALTODAY_RUR') or 0, **extra)
        else:
            quiet(k, to_px(prev) if prev else None, **extra)


index22 = {}
div_calendar22 = {}


def remember_div22(code, data, now):
    today = datetime.fromtimestamp(now,MSK).date().isoformat()
    div_calendar22[code] = [dict(code=code, day=x['registryclosedate'][:10], amount=float(x['value']),cur=x.get('currencyid') or 'RUB')
                            for x in rows(data,'dividends') if x.get('registryclosedate') and x.get('value') and x['registryclosedate'][:10]>=today]


def index_comparison22(db,c,u,t,total):
    if not index22.get('value') or not 0<=t-index22['t']<1800:
        return None
    d=bank.day(t)
    dep=bank.first(db,'SELECT deposited FROM inv_acct WHERE c=? AND u=?',c,u)
    db.execute('INSERT OR REPLACE INTO bench22 VALUES(?,?,?,?,?,?)',(c,u,d,index22['value'],total,dep))
    base=db.execute('SELECT day,idx,capital,dep FROM bench22 WHERE c=? AND u=? AND day<? AND capital>0 ORDER BY day DESC LIMIT 1',(c,u,d)).fetchone()
    if not base:
        return None
    date,idx,capital,old=base
    return dict(day=date,index=round(100*(index22['value']/idx-1),3),account=round(100*(total-capital-dep+old)/capital,3))


async def fetch_index22(session):
    data = await moex_get(session,'engines/stock/markets/index/boards/SNDX/securities/IMOEX.json')
    m = next(iter(rows(data,'marketdata')), {})
    if m.get('CURRENTVALUE'):
        index22.update(value=float(m['CURRENTVALUE']),t=now_ts())


# The CBR publishes the next day's rate on working days around 15:30 MSK; XML_daily returns it at once.
# The game uses the latest published rate from the moment it is fetched (waiting for its date would leave
# the next rate known for hours). To leave no window at the old rate, the feed polls every 5 minutes in
# FX_POLL, and conversion pauses in FX_WAIT until the rate dated after today has arrived.
FX_POLL = (14 * 60, 17 * 60)        # minutes of the Moscow day
FX_WAIT = (15 * 60, 17 * 60)


def fx_day(rate):
    try:
        return datetime.strptime(rate[1], '%d.%m.%Y').date()
    except (TypeError, ValueError):
        return None


def fx_interval(now):
    d = datetime.fromtimestamp(now, MSK)
    return 300 if d.weekday() < 5 and FX_POLL[0] <= d.hour * 60 + d.minute < FX_POLL[1] else 3600


def fx_pending(now):
    """A working-day afternoon before the next day's rate has been fetched."""
    d = datetime.fromtimestamp(now, MSK)
    return bool(fx and d.weekday() < 5 and FX_WAIT[0] <= d.hour * 60 + d.minute < FX_WAIT[1] and (fx_day(fx) or d.date()) <= d.date())


async def cbr(session):
    global fx
    async with session.get('https://www.cbr.ru/scripts/XML_daily.asp') as r:
        r.raise_for_status()
        root = ElementTree.fromstring(await r.read())
    day = datetime.strptime(root.attrib['Date'], '%d.%m.%Y').replace(tzinfo=MSK)
    if abs(time.time() - day.timestamp()) > 8 * 86400:
        return
    if fx and fx_day(fx) and day.date() < fx_day(fx):  # a stale copy never replaces a newer rate
        return
    v = root.find("./Valute[CharCode='USD']")
    fx = (Decimal(v.findtext('Value').replace(',', '.')) / int(v.findtext('Nominal')), root.attrib['Date'], time.time())


async def yahoo(session, batch):
    async with session.get('https://query1.finance.yahoo.com/v8/finance/spark',
                           params=dict(symbols=','.join(batch), range='1d', interval='5m')) as r:
        r.raise_for_status()
        data = await r.json(content_type=None)
    for k in batch:
        d = data.get(k)
        if not isinstance(d, dict):
            continue
        pts = [(t, c) for t, c in zip(d.get('timestamp') or [], d.get('close') or []) if c]
        fund = k in US_FUNDS
        INST[k] = dict(code=k, name=names.get(k, k), cat='fund' if fund else 'us', cur='USD', lot=1, kind='fund' if fund else 'share', board='US')
        prev = to_px(d['previousClose']) if d.get('previousClose') else None
        if pts:
            px = to_px(pts[-1][1])
            note_gap(k, px, prev, (Q.get(k) or {}).get('px'), now_ts())
            publish(k, px, pts[-1][0], prev)
        else:
            quiet(k, prev)


kraken_pairs = {}


async def kraken(session):
    if not kraken_pairs:
        async with session.get('https://api.kraken.com/0/public/AssetPairs') as r:
            r.raise_for_status()
            pairs = (await r.json())['result']
        by_ws = {v.get('wsname'): k for k, v in pairs.items()}
        kraken_pairs.update({by_ws[ws]: code for code, (_, ws) in CRYPTO.items() if ws in by_ws})
    async with session.get('https://api.kraken.com/0/public/Ticker', params=dict(pair=','.join(kraken_pairs))) as r:
        r.raise_for_status()
        d = await r.json()
    check(not d.get('error'), 'Kraken: ticker unavailable')
    received = set()
    for key, v in (d.get('result') or {}).items():
        code = kraken_pairs.get(key)
        if not code:
            continue
        received.add(code)
        INST[code] = dict(code=code, name=CRYPTO[code][0], cat='crypto', cur='USD', lot=1, kind='crypto', board='Kraken')
        prev, turnover = to_px(v['o']), int(Decimal(v['v'][1]) * Decimal(v['c'][0]))
        try:
            # The ticker response does not timestamp its last trade. Never
            # substitute the poll time; request a timestamped public trade.
            async with session.get('https://api.kraken.com/0/public/Trades', params=dict(pair=key, count=1)) as r:
                r.raise_for_status()
                data = await r.json()
            check(not data.get('error'), 'Kraken: trades unavailable')
            trades = data.get('result', {}).get(key) or []
            if trades:
                trade = max(trades, key=lambda x: float(x[2]))
                publish(code, to_px(trade[0]), int(float(trade[2])), prev, turnover)
            else:
                quiet(code, prev)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError, IndexError):
            unavailable(code)
        await asyncio.sleep(1)
    for code in set(kraken_pairs.values()) - received:
        unavailable(code)


async def kraken_worker(session):
    """Poll separately so per-pair crypto requests cannot delay MOEX/Yahoo."""
    while True:
        try:
            await kraken(session)
            status['ok']['Kraken'] = now_ts()
            status['errors'].pop('Kraken', None)
        except Exception as e:
            status['errors']['Kraken'] = str(getattr(e, 'status', '') or type(e).__name__)
            for code in kraken_pairs.values():
                unavailable(code)
        await asyncio.sleep(10)


async def name_worker(connect, session):
    """Company names for US tickers, one request at a time, kept in the database."""
    for k in US:
        if k in names:
            continue
        try:
            async with session.get('https://query1.finance.yahoo.com/v8/finance/chart/' + k, params=dict(range='1d', interval='1d')) as r:
                m = (await r.json(content_type=None))['chart']['result'][0]['meta']
            n = m.get('shortName') or m.get('longName')
            if n:
                names[k] = n
                if k in INST:
                    INST[k]['name'] = n
                with closing(connect()) as db, db:
                    db.execute('INSERT OR REPLACE INTO inv_names VALUES(?,?)', (k, n))
        except Exception:
            pass
        await asyncio.sleep(1.5)


async def feeds(connect):
    headers = {'User-Agent': 'Mozilla/5.0 (P28 paper exchange)'}
    async with aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(total=15), headers=headers) as session:
        names_task = asyncio.create_task(name_worker(connect, session))
        crypto_task = asyncio.create_task(kraken_worker(session))
        last = dict(moex=0, us=0, fx=0)
        try:
            while True:
                now = time.time()

                async def run(name, coro, codes=()):
                    try:
                        await coro
                        status['ok'][name] = now_ts()
                        status['errors'].pop(name, None)
                    except Exception as e:
                        status['errors'][name] = str(getattr(e, 'status', '') or type(e).__name__)
                        for code in codes:
                            unavailable(code)
                jobs = []
                if now - last['fx'] >= fx_interval(now) or not fx:
                    jobs.append(run('ЦБ РФ', cbr(session)))
                    last['fx'] = now
                if now - last['moex'] >= 30:
                    jobs.append(run('IMOEX',fetch_index22(session)))
                    jobs += [run('MOEX ' + b, moex_board(session, b),
                                 [k for k, i in INST.items() if i.get('board') == b]) for b in MOEX_BOARDS]
                    last['moex'] = now
                await asyncio.gather(*jobs)
                if now - last['us'] >= 60:
                    last['us'] = now
                    for i in range(0, len(US), 20):
                        batch = US[i:i + 20]
                        await run('Yahoo', yahoo(session, batch), batch)
                        await asyncio.sleep(.3)
                    print('InvestFeed', len(INST), 'quotes', sum(1 for q in Q.values() if q.get('px')), 'fx', bool(fx), status['errors'], flush=True)
                await asyncio.sleep(10)
        finally:
            names_task.cancel()
            crypto_task.cancel()
            await asyncio.gather(names_task, crypto_task, return_exceptions=True)


def held_codes():
    return held_cache


held_cache = []


# ---------------------------------------------------------------- orders

def place(db, c, u, a, b, t):
    code, side, kind = b.get('code'), b.get('side'), b.get('kind')
    i = INST.get(code)
    check(i, 'Инструмент не найден')
    check(side in ('buy', 'sell') and kind in ('market', 'limit', 'stop'), 'Проверь тип заявки')
    check(not (kind == 'stop' and side == 'buy'), 'Стоп-заявка бывает только на продажу')
    q = b.get('q')
    check(type(q) == int and 0 < q <= 10**15, 'Проверь количество')
    check(q % (i['lot'] * unit(code) if i['kind'] != 'crypto' else 1) == 0, 'Количество должно быть кратно лоту: ' + str(i['lot']))
    quote = Q.get(code) or {}
    ref = mark(quote)
    check(ref, 'Нет цены по инструменту')
    check(i['cur'] != 'USD' or fx_fresh(t), 'Ожидаем свежий курс ЦБ для долларовых заявок')
    target = 0
    if kind != 'market':
        target = b.get('target')
        check(type(target) == int and 0 < target < 10**14, 'Проверь цену')
        if kind == 'stop':
            check(target < ref, 'Стоп-цена должна быть ниже текущей')
    check(bank.first(db, "SELECT count(*) FROM inv_order WHERE c=? AND u=? AND status='open'", c, u) < MAX_ORDERS, 'Уже 50 активных заявок')
    px = target or ref
    nkd = quote.get('nkd') or 0
    amount = money(q, px + nkd, code, True)
    check(amount >= 1, 'Сумма слишком мала')
    cap = max(CAP_RUB * 100, (quote.get('turnover') or 0) * CAP_SHARE)  # kopecks: 1% of turnover in rubles
    check(rub(amount, i['cur']) <= cap, 'Слишком крупная заявка для оборота бумаги: не больше ' + f'{cap // 100:,}'.replace(',', ' ') + ' ₽')
    hold = 0
    leg = 'rub' if i['cur'] == 'RUB' else 'usd'
    if side == 'buy':
        hold = amount * (103 if kind == 'market' else 100) // 100
        hold += fee(hold)
        check(a[leg] - a[leg + '_hold'] >= hold, 'Недостаточно ' + ('рублей' if leg == 'rub' else 'долларов') + ' на счёте')
        db.execute(f'UPDATE inv_acct SET {leg}_hold={leg}_hold+? WHERE c=? AND u=?', (hold, c, u))
    else:
        have = bank.first(db, 'SELECT q FROM inv_pos WHERE c=? AND u=? AND code=?', c, u, code)
        check(q <= have - locked(db, c, u, code), 'Недостаточно бумаг: часть уже в заявках')
    db.execute("INSERT INTO inv_order(c,u,code,side,kind,q,target,t,hold,cur,status) VALUES(?,?,?,?,?,?,?,?,?,?,'open')",
               (c, u, code, side, kind, q, target, t, hold, i['cur']))


def close(db, o, status_, note=''):
    changed = db.execute("UPDATE inv_order SET status=?,note=? WHERE id=? AND status='open'", (status_, note, o['id'])).rowcount
    if not changed:
        return False
    if o['hold']:
        leg = 'rub' if o['cur'] == 'RUB' else 'usd'
        db.execute(f'UPDATE inv_acct SET {leg}_hold={leg}_hold-? WHERE c=? AND u=?', (o['hold'], o['c'], o['u']))
    db.execute('UPDATE inv_acct SET rev=rev+1 WHERE c=? AND u=?', (o['c'], o['u']))
    return True


def ready(o, quote, now):
    """The order may fill only on a trade printed after it was placed."""
    if not fresh(quote, now) or not quote.get('px') or quote['t'] <= o['t']:
        return False
    px = quote['px']
    if o['kind'] == 'market':
        return True
    if o['kind'] == 'limit':
        return px <= o['target'] if o['side'] == 'buy' else px >= o['target']
    return px <= o['target']


def fill(db, o, quote, now):
    if not ready(o, quote, now) or o['code'] not in INST:
        return False
    if o['cur'] == 'USD' and not fx_fresh(now):
        return False
    if not ca_clear(o['code'], now):
        return False
    c, u, code = o['c'], o['u'], o['code']
    i = INST[code]
    px, nkd = quote['px'], quote.get('nkd') or 0
    leg = 'rub' if o['cur'] == 'RUB' else 'usd'
    if not close(db, o, 'done'):
        return False
    a = acct(db, c, u)
    name = i['name']
    if o['side'] == 'buy':
        amount = money(o['q'], px + nkd, code, True)
        f = fee(amount)
        if a[leg] - a[leg + '_hold'] < amount + f:
            db.execute("UPDATE inv_order SET status='cancel',note=? WHERE id=?", ('Цена выросла: не хватило средств', o['id']))
            return True
        db.execute(f'UPDATE inv_acct SET {leg}={leg}-? WHERE c=? AND u=?', (amount + f, c, u))
        db.execute('''INSERT INTO inv_pos VALUES(?,?,?,?,?,?) ON CONFLICT(c,u,code) DO UPDATE SET q=q+excluded.q,cost=cost+excluded.cost''',
                   (c, u, code, o['q'], amount + f, now))
        tx(db, c, u, now, 'buy', code, o['q'], px, -amount, f, o['cur'], 'Покупка · ' + name)
    else:
        p = positions(db, c, u).get(code)
        if not p or p['q'] < o['q']:
            db.execute("UPDATE inv_order SET status='cancel',note=? WHERE id=?", ('Бумаг уже нет', o['id']))
            return True
        amount = money(o['q'], px + nkd, code, False)
        f = fee(amount)
        part = p['cost'] * o['q'] // p['q']
        if p['q'] == o['q']:
            db.execute('DELETE FROM inv_pos WHERE c=? AND u=? AND code=?', (c, u, code))
        else:
            db.execute('UPDATE inv_pos SET q=q-?,cost=cost-? WHERE c=? AND u=? AND code=?', (o['q'], part, c, u, code))
        db.execute(f'UPDATE inv_acct SET {leg}={leg}+? WHERE c=? AND u=?', (amount - f, c, u))
        profit = rub(amount - f - part, o['cur'])
        db.execute('UPDATE inv_acct SET realized=realized+?,tax_base=tax_base+? WHERE c=? AND u=?', (profit, profit, c, u))
        tx(db, c, u, now, 'sell', code, o['q'], px, amount, f, o['cur'], 'Продажа · ' + name)
    db.execute('UPDATE inv_order SET fill_px=?,fill_t=? WHERE id=?', (px, now, o['id']))
    to_pool(db, c, u, now, rub(f, o['cur']), 'Биржа · комиссия брокера')
    return True


def order_rows(db, where, params=()):
    cols = ('id', 'c', 'u', 'code', 'side', 'kind', 'q', 'target', 't', 'hold', 'cur', 'status', 'fill_px', 'fill_t', 'note')
    return [dict(zip(cols, r)) for r in db.execute('SELECT ' + ','.join(cols) + ' FROM inv_order WHERE ' + where + ' ORDER BY id', params)]


def sweep(connect, now=None):
    initial = now if now is not None else now_ts()
    with closing(connect()) as db, db:
        todo = [o for o in order_rows(db, "status='open'") if ready(o, Q.get(o['code']), initial) and ca_clear(o['code'], initial)]
        if not todo:
            return 0
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        done = 0
        # Re-read order and quote after taking the write lock; a cancellation,
        # corporate event or feed update may have happened while waiting.
        for o in order_rows(db, "status='open'"):
            quote = Q.get(o['code'])
            if fill(db, o, quote, now_ts() if now is None else now):
                done += 1
        return done


# ---------------------------------------------------------------- corporate events

def pay_income(db, c, u, code, key, amount, cur, label, t):
    """Coupon, amortization or dividend: credited once, net of income tax."""
    if not db.execute('INSERT OR IGNORE INTO inv_event VALUES(?,?,?)', (c, u, key)).rowcount:
        return 0
    tax = amount * NDFL // 100
    leg = 'rub' if cur == 'RUB' else 'usd'
    db.execute(f'UPDATE inv_acct SET {leg}={leg}+?,realized=realized+? WHERE c=? AND u=?', (amount - tax, rub(amount - tax, cur), c, u))
    if tax:
        to_pool(db, c, u, t, rub(tax, cur), 'Биржа · НДФЛ ' + str(NDFL) + '%')
    tx(db, c, u, t, 'income', code, 0, 0, amount - tax, tax, cur, label + (f' · НДФЛ {NDFL}%' if tax else ''))
    return amount - tax


def day_ts(d):
    return int(datetime.fromisoformat(d[:10]).replace(tzinfo=MSK).timestamp())


def bond_events(db, code, data, now):
    """data: ISS bondization. Coupons go to holders at the record date, amortizations reduce the bond."""
    today = datetime.fromtimestamp(now, MSK).date().isoformat()
    holders = db.execute('SELECT c,u,q,cost,since FROM inv_pos WHERE code=?', (code,)).fetchall()
    if not holders:
        return
    coupons = rows(data, 'coupons')
    amorts = rows(data, 'amortizations')
    for c, u, q, cost, since in holders:
        for cp in coupons:
            d, rec, v = cp.get('coupondate'), cp.get('recorddate') or cp.get('coupondate'), cp.get('value_rub')
            if not d or not v or d > today or since >= day_ts(rec) + 86400 or day_ts(d) < now - 10 * 86400:
                continue
            pay_income(db, c, u, code, 'cpn:' + code + ':' + d, money(q, to_px(v), code, False), 'RUB', 'Купон · ' + INST.get(code, {}).get('name', code), now)
        left = [a for a in amorts if a.get('amortdate') and a.get('value_rub')]
        for n, am in enumerate(left):
            d = am['amortdate']
            if d > today or since >= day_ts(d) or day_ts(d) < now - 10 * 86400:
                continue
            key = 'amort:' + code + ':' + d
            if db.execute('SELECT 1 FROM inv_event WHERE c=? AND u=? AND key=?', (c, u, key)).fetchone():
                continue
            pos = positions(db, c, u).get(code)
            if not pos:
                break
            rest = sum(Decimal(str(x['value_rub'])) for x in left[n:])
            share = Decimal(str(am['value_rub'])) / rest if rest else Decimal(1)
            amount = money(pos['q'], to_px(am['value_rub']), code, False)
            db.execute('INSERT INTO inv_event VALUES(?,?,?)', (c, u, key))
            part = int(pos['cost'] * share)
            db.execute('UPDATE inv_acct SET rub=rub+?,realized=realized+?,tax_base=tax_base+? WHERE c=? AND u=?', (amount, amount - part, amount - part, c, u))
            last = share >= 1 or n == len(left) - 1
            tx(db, c, u, now, 'income', code, pos['q'] if last else 0, 0, amount, 0, 'RUB', ('Погашение · ' if last else 'Амортизация · ') + INST.get(code, {}).get('name', code))
            if last:
                db.execute('DELETE FROM inv_pos WHERE c=? AND u=? AND code=?', (c, u, code))
                for o in order_rows(db, "c=? AND u=? AND code=? AND status='open'", (c, u, code)):
                    close(db, o, 'cancel', 'Облигация погашена')
            else:
                db.execute('UPDATE inv_pos SET cost=cost-? WHERE c=? AND u=? AND code=?', (part, c, u, code))


def held_at(db, c, u, code, t):
    """Units held at time t (an ex-date): today's position with every later buy, sell, transfer and split undone."""
    q = bank.first(db, 'SELECT q FROM inv_pos WHERE c=? AND u=? AND code=?', c, u, code)
    for kind, n in db.execute("SELECT kind,q FROM inv_tx WHERE c=? AND u=? AND code=? AND t>=? AND kind IN ('buy','sell','move','split')", (c, u, code, t)):
        q += n if kind == 'sell' else -n
    return max(0, q)


def owners_at(db, code, t):
    """Current holders and everyone who sold after t: both may have held the paper at t."""
    return db.execute("SELECT c,u FROM inv_pos WHERE code=? UNION SELECT c,u FROM inv_tx WHERE code=? AND kind='sell' AND t>=?", (code, code, t)).fetchall()


def pay_dividend(db, code, t, px, cur, key, label, now):
    """Dividend of px per unit to whoever held the paper at the ex-date t, once per holder."""
    for c, u in owners_at(db, code, t):
        q = held_at(db, c, u, code, t)
        if q > 0:
            pay_income(db, c, u, code, key, money(q, px, code, False), cur, label, now)


def split(db, code, t, num, den, label):
    """Only the units held at the ex-date t are split; later purchases were already made at the new price.
    The cost of the position stays the same; a reverse split rounds the held part down.
    Orders placed before t are restated in the new units."""
    who = owners_at(db, code, t) + db.execute("SELECT DISTINCT c,u FROM inv_order WHERE code=? AND status='open' AND t<?", (code, t)).fetchall()
    for c, u in dict.fromkeys(who):
        if not db.execute('INSERT OR IGNORE INTO inv_event VALUES(?,?,?)', (c, u, f'split:{code}:{t}')).rowcount:
            continue
        q = held_at(db, c, u, code, t)
        pos = positions(db, c, u).get(code)
        new = pos['q'] if pos else 0
        if q:
            delta = q * num // den - q
            new = max(0, new + delta)
            if new <= 0:
                db.execute('DELETE FROM inv_pos WHERE c=? AND u=? AND code=?', (c, u, code))
            elif pos:
                db.execute('UPDATE inv_pos SET q=? WHERE c=? AND u=? AND code=?', (new, c, u, code))
            else:  # sold after the ex-date at the new price: the new units come at no cost
                db.execute('INSERT INTO inv_pos VALUES(?,?,?,?,?,?)', (c, u, code, new, 0, t))
            tx(db, c, u, t, 'split', code, delta, 0, 0, 0, INST.get(code, {}).get('cur') or 'USD', label)
        for o in order_rows(db, "c=? AND u=? AND code=? AND status='open' AND t<?", (c, u, code, t)):
            db.execute('UPDATE inv_order SET q=?,target=? WHERE id=?', (max(1, o['q'] * num // den), o['target'] * den // num, o['id']))
        left = locked(db, c, u, code)
        for o in order_rows(db, "c=? AND u=? AND code=? AND status='open' AND side='sell'", (c, u, code))[::-1]:
            if left <= new:
                break
            close(db, o, 'cancel', 'Сплит: бумаг меньше, чем в заявке')
            left -= o['q']


def us_events(db, code, events, now):
    """Yahoo dividends (ex-date) and splits, applied to the units held at that date."""
    name = INST.get(code, {}).get('name', code)
    evs = [(int(d['date']), 0, d) for d in (events.get('dividends') or {}).values()] + \
          [(int(s['date']), 1, s) for s in (events.get('splits') or {}).values()]
    for t, is_split, e in sorted(evs, key=lambda x: x[:2]):
        if t > now or t < now - 10 * 86400:
            continue
        if not is_split:
            pay_dividend(db, code, t, to_px(e['amount']), 'USD', f'div:{code}:{t}', 'Дивиденды · ' + name, now)
            continue
        num, den = int(e.get('numerator') or 1), int(e.get('denominator') or 1)
        if num != den and num > 0 and den > 0:
            split(db, code, t, num, den, f'Сплит {num}:{den} · ' + name)


def ru_events(db, code, data, now):
    """ISS dividends of a Moscow share. With T+1 settlement the registry close date is the ex-date:
    whoever held the share when that day began is in the registry and is paid, net of NDFL, once."""
    name = INST.get(code, {}).get('name', code)
    for x in rows(data, 'dividends'):
        d, v = (x.get('registryclosedate') or '')[:10], x.get('value')
        cur = {'RUB': 'RUB', 'SUR': 'RUB', 'USD': 'USD'}.get(x.get('currencyid') or 'RUB')
        if not d or not v or not cur:
            continue
        t = day_ts(d)
        if t > now or t < now - 10 * 86400:
            continue
        pay_dividend(db, code, t, to_px(v), cur, f'div:{code}:{d}', 'Дивиденды · ' + name, now)


# A split shows up as a price gap before the event feed reports it. Until the events of a US
# paper are fetched after such a gap, its orders do not fill: no one trades the new price
# against a position that has not been split yet.
GAP = 35                            # percent
CA_HOLD = 6 * 3600                  # give up waiting if the event feed stays down this long
ca_suspect = {}                     # code -> when a gap was noticed
ca_checked = {}                     # code -> when the corporate actions were last fetched and applied
ca_sig = {}                         # code -> previous close that already raised a gap


def note_gap(code, px, prev, last, now):
    jump = lambda a, b: bool(a and b and abs(a - b) * 100 > GAP * b)
    if jump(px, prev) and ca_sig.get(code) != prev:
        ca_sig[code] = prev
        ca_suspect[code] = now
    elif jump(px, last):
        ca_suspect[code] = now


def ca_clear(code, now):
    t = ca_suspect.get(code)
    return not t or ca_checked.get(code, 0) >= t or now - t > CA_HOLD


def event_codes(db, now):
    """Papers whose events matter: held now, or sold recently (a seller may still be owed a dividend)."""
    held = [k for k, in db.execute('SELECT DISTINCT code FROM inv_pos')]
    held_cache[:] = held
    sold = [k for k, in db.execute("SELECT DISTINCT code FROM inv_tx WHERE kind='sell' AND t>=?", (now - 11 * 86400,))]
    return list(dict.fromkeys(held + sold))


async def check_events(session, connect, code):
    i = INST.get(code) or {}
    if i.get('kind') == 'bond':
        data = await moex_get(session, f'securities/{code}/bondization.json', limit='unlimited')
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            bond_events(db, code, data, now_ts())
    elif i.get('board') == 'TQBR' and i.get('cat') == 'ru':
        data = await moex_get(session, f'securities/{code}/dividends.json')
        remember_div22(code, data, now_ts())
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            ru_events(db, code, data, now_ts())
    elif i.get('board') == 'US':
        start = now_ts()
        async with session.get('https://query1.finance.yahoo.com/v8/finance/chart/' + code,
                               params=dict(range='1mo', interval='1d', events='div,splits')) as r:
            ev = ((await r.json(content_type=None))['chart']['result'][0]).get('events') or {}
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            us_events(db, code, ev, now_ts())
        ca_checked[code] = start


async def events_worker(connect):
    """Every held paper each half hour; a US paper with a fresh price gap within a minute."""
    headers = {'User-Agent': 'Mozilla/5.0 (P28 paper exchange)'}
    async with aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(total=15), headers=headers) as session:
        last = 0
        while True:
            try:
                now = now_ts()
                codes = []
                if now - last >= 1800:
                    last = now
                    with closing(connect()) as db:
                        codes = event_codes(db, now)
                codes += [k for k in list(ca_suspect) if not ca_clear(k, now) and k not in codes and (INST.get(k) or {}).get('board') == 'US']
                for code in codes:
                    try:
                        await check_events(session, connect, code)
                    except Exception as e:
                        print('InvestEvents', code, type(e).__name__, flush=True)
                    await asyncio.sleep(1)
            except Exception as e:
                print('InvestEvents', type(e).__name__, flush=True)
            await asyncio.sleep(30)


async def order_worker(connect):
    while True:
        try:
            await asyncio.to_thread(sweep, connect)
        except Exception as e:
            print('InvestOrders', type(e).__name__, e, flush=True)
        await asyncio.sleep(2)


# ---------------------------------------------------------------- account

def migrate(db, c, u, t):
    """Positions of the first exchange, bought straight from the wallet, move to the broker account."""
    row = db.execute('SELECT body FROM stock_real WHERE c=? AND u=?', (c, u)).fetchone()
    if not row:
        return
    old = json.loads(row[0])
    usd = {k for k, p in old.get('positions', {}).items() if k in CRYPTO or k in US}
    check(not usd or fx, 'Загружаем курс ЦБ. Откройте Биржу через минуту')
    paid = 0
    for k, p in old.get('positions', {}).items():
        if not p.get('q') or not p.get('cost'):
            continue
        cost = p['cost'] * 100
        if k in usd:
            cost = int(Decimal(cost) / fx[0])
        db.execute('INSERT OR REPLACE INTO inv_pos VALUES(?,?,?,?,?,?)', (c, u, k, int(p['q']), cost, t))
        paid += p['cost'] * 100
        tx(db, c, u, t, 'move', k, int(p['q']), 0, 0, 0, 'USD' if k in usd else 'RUB', 'Перенос с прежней Биржи')
    db.execute('UPDATE inv_acct SET deposited=deposited+? WHERE c=? AND u=?', (paid, c, u))
    db.execute('DELETE FROM stock_real WHERE c=? AND u=?', (c, u))


def transfer(db, c, u, a, b, t):
    n = b.get('amount')
    check(type(n) == int and 0 < n <= 10**10, 'Проверь сумму')
    if b['op'] == 'deposit':
        try:
            bank.log(db, c, u, t, 'invest', n, -n, 'Биржа · пополнение счёта')
        except ValueError:
            check(False, 'В кошельке недостаточно ₽')
        db.execute('UPDATE inv_acct SET rub=rub+?,deposited=deposited+? WHERE c=? AND u=?', (n * 100, n * 100, c, u))
        tx(db, c, u, t, 'deposit', '', 0, 0, n * 100, 0, 'RUB', 'Пополнение из кошелька')
        return 'Счёт пополнен на ' + str(n) + ' ₽'
    check(n * 100 <= a['rub'] - a['rub_hold'], 'На счёте недостаточно свободных рублей')
    base = min(n * 100, max(0, a['tax_base']))
    tax = -(-base * NDFL // 100 // 100) * 100 if NDFL else 0
    db.execute('UPDATE inv_acct SET rub=rub-?,deposited=deposited-?,tax_base=tax_base-? WHERE c=? AND u=?', (n * 100, n * 100, base, c, u))
    bank.log(db, c, u, t, 'invest', n - tax // 100, n - tax // 100, 'Биржа · вывод на кошелёк' + (f' · НДФЛ {tax // 100} ₽' if tax else ''))
    if tax:
        to_pool(db, c, u, t, tax, 'Биржа · НДФЛ ' + str(NDFL) + '%')
    tx(db, c, u, t, 'withdraw', '', 0, 0, -n * 100, tax, 'RUB', 'Вывод в кошелёк' + (f' · НДФЛ {NDFL}% с прибыли' if tax else ''))
    return 'Выведено ' + str(n - tax // 100) + ' ₽' + (f', НДФЛ {tax // 100} ₽' if tax else '')


def convert(db, c, u, a, b, t):
    """Buy or sell dollars at the CBR rate with a 0.5% spread."""
    check(fx_fresh(t), 'Нет свежего курса ЦБ')
    check(not fx_pending(t), 'ЦБ публикует новый курс. Обмен откроется через несколько минут')
    cents = b.get('usd')
    check(type(cents) == int and 0 < cents <= 10**12, 'Проверь сумму')
    rate = fx[0]
    mid = Decimal(cents) * rate
    spread = int(mid * FX_BP / 10000) + 1
    if b.get('side') == 'buy':
        cost = int(mid) + spread
        check(cost <= a['rub'] - a['rub_hold'], 'Недостаточно рублей на счёте')
        db.execute('UPDATE inv_acct SET rub=rub-?,usd=usd+? WHERE c=? AND u=?', (cost, cents, c, u))
        tx(db, c, u, t, 'fx', 'USD', cents, to_px(rate), -cost, spread, 'RUB', 'Покупка долларов по курсу ЦБ ' + str(round(rate, 4)))
    else:
        check(cents <= a['usd'] - a['usd_hold'], 'Недостаточно долларов на счёте')
        got = max(0, int(mid) - spread)
        db.execute('UPDATE inv_acct SET rub=rub+?,usd=usd-? WHERE c=? AND u=?', (got, cents, c, u))
        tx(db, c, u, t, 'fx', 'USD', -cents, to_px(rate), got, spread, 'RUB', 'Продажа долларов по курсу ЦБ ' + str(round(rate, 4)))
    to_pool(db, c, u, t, spread, 'Биржа · конвертация')
    return 'Обмен выполнен'


def quote_view(code):
    i, q = INST[code], Q.get(code) or {}
    source = {'US': 'Yahoo Finance', 'Kraken': 'Kraken'}.get(i.get('board'), 'Мосбиржа ISS' if i.get('board') else '')
    return [i['name'], i['cat'], i['cur'], i['lot'], q.get('px'), q.get('prev'), q.get('t', 0), q.get('nkd') or 0,
            int((q.get('turnover') or 0)), i.get('kind'), source, q.get('seen', 0), fresh(q, now_ts())]


def catalog():
    return {k: quote_view(k) for k in list(INST) if k in Q}


def bond_info(code):
    i, q = INST.get(code) or {}, Q.get(code) or {}
    if i.get('kind') != 'bond':
        return None
    return dict(face=i.get('face'), coupon=i.get('coupon'), next=i.get('next_coupon'), mat=i.get('mat'), percent=i.get('percent'), pct=q.get('pct'))


def account(db, c, u, n, b, t):
    bank.ensure(db, c, u, n)
    bank.daily(db, c, u, t)
    acct(db, c, u)
    migrate(db, c, u, t)
    a = acct(db, c, u)
    op = b.get('op', 'view')
    note = ''
    if op not in ('view', 'catalog'):
        check(b.get('rev') == a['rev'], 'Счёт изменился. Обновите данные')
        if op in ('deposit', 'withdraw'):
            note = transfer(db, c, u, a, b, t)
        elif op == 'fx':
            note = convert(db, c, u, a, b, t)
        elif op == 'order':
            place(db, c, u, a, b, t)
            note = 'Заявка принята · исполнится по следующей цене сделки на бирже'
        elif op == 'cancel':
            o = order_rows(db, "id=? AND c=? AND u=? AND status='open'", (b.get('id'), c, u))
            check(o, 'Заявка уже исполнена или отменена')
            close(db, o[0], 'cancel', 'Отменена вами')
            note = 'Заявка отменена'
        else:
            check(False, 'Неизвестное действие')
        if op != 'cancel':  # close() already increments the revision.
            db.execute('UPDATE inv_acct SET rev=rev+1 WHERE c=? AND u=?', (c, u))
        a = acct(db, c, u)
    pos = positions(db, c, u)
    total = value(db, c, u)
    today = datetime.fromtimestamp(t, MSK).date().isoformat()
    valuation=valuation32(pos,a['usd'],t)
    if valuation['complete']:
        db.execute('INSERT OR REPLACE INTO inv_snap VALUES(?,?,?,?)', (c, u, today, total))
    snaps = db.execute('SELECT d,value FROM inv_snap WHERE c=? AND u=? ORDER BY d DESC LIMIT 366', (c, u)).fetchall()[::-1]
    before = [v for d, v in snaps if d < today]
    ranking = []
    for uid, name in db.execute('SELECT a.u,p.n FROM inv_acct a JOIN b11_user p ON p.c=a.c AND p.u=a.u WHERE a.c=?', (c,)).fetchall():
        dep = bank.first(db, 'SELECT deposited FROM inv_acct WHERE c=? AND u=?', c, uid)
        if not dep:
            continue
        usd_cash=bank.first(db,'SELECT usd FROM inv_acct WHERE c=? AND u=?',c,uid)
        if not valuation32(positions(db,c,uid),usd_cash,t)['complete']:continue
        gain = value(db, c, uid) - dep
        ranking.append(dict(name=name, gain=gain, pct=round(gain * 100 / dep, 1) if dep > 0 else 0))
    popular = dict(db.execute('SELECT code,count(*) FROM inv_pos WHERE c=? GROUP BY code ORDER BY 2 DESC LIMIT 20', (c,)).fetchall())
    for k in pos:
        if k not in INST:
            INST[k] = dict(code=k, name=k, cat='us' if k in US else 'crypto' if k in CRYPTO else 'ru', cur='USD' if k in US or k in CRYPTO else 'RUB', lot=1,
                           kind='crypto' if k in CRYPTO else 'share', board='')
    orders = order_rows(db, "c=? AND u=? AND status='open'", (c, u))[::-1] + \
        order_rows(db, "c=? AND u=? AND status<>'open' AND id IN (SELECT id FROM inv_order WHERE c=? AND u=? AND status<>'open' ORDER BY id DESC LIMIT 40)", (c, u, c, u))[::-1]
    history = [dict(zip(('id', 't', 'kind', 'code', 'q', 'px', 'amount', 'fee', 'cur', 'label'), r)) for r in db.execute(
        'SELECT id,t,kind,code,q,px,amount,fee,cur,label FROM inv_tx WHERE c=? AND u=? ORDER BY id DESC LIMIT 100', (c, u))]
    club = bank.state(db, c, u, t)
    loan = (bank.loan(db, c, u, t) or {}).get('owed', 0)
    peers = club['peers']['deals']
    owe = sum(min(x['n'], x['owed']) for x in peers if x['status'] == 'live' and not x['out'])
    lent = sum(min(x['n'], x['owed']) for x in peers if x['status'] == 'live' and x['out'])
    principal = (club['vault']['loan'] or {}).get('principal',0)
    debt = principal + owe + bank.business(db,c,u)[1]
    wealth = club['safe'] + club['vault']['savings'] + club['ingame']['total'] + lent - debt
    if valuation['complete']:
        db.execute('INSERT OR REPLACE INTO club_snap22 VALUES(?,?,?,?)',(c,u,today,wealth))
    series = db.execute('SELECT d,value FROM club_snap22 WHERE c=? AND u=? ORDER BY d DESC LIMIT 366',(c,u)).fetchall()[::-1]
    out = dict(a, valuation=valuation, benchmark=index_comparison22(db,c,u,t,total) if valuation['complete'] else None,
               dividends=[x for code in pos for x in div_calendar22.get(code,[]) if x['day']>=today],
               positions=pos, wealth=series, rich=club['rich'], breakdown=club['ingame'], journal=club['history'], value=total, prev=before[-1] if before else None, snaps=snaps, orders=orders, history=history,
               ranking=sorted(ranking, key=lambda r: -r['gain']), popular=popular, note=note, now=t,
               fx=[str(fx[0]), fx[1]] if fx else None, fx_fresh=fx_fresh(t), fee_bp=FEE_BP, fx_bp=FX_BP, ndfl=NDFL,
               wallet=club['safe'], capital=dict(wallet=club['safe'], savings=club['vault']['savings'], invest=total // 100,
                                                ingame=club['ingame']['total'] - club['ingame'].get('invest', 0), lent=lent, debt=debt),
               bonds={k: bond_info(k) for k in pos if bond_info(k)})
    if op == 'catalog' or b.get('full'):
        out['catalog'] = catalog()
    else:
        out['catalog'] = {k: quote_view(k) for k in set(pos) | {o['code'] for o in orders} | set(popular) if k in INST}
    return out


# ---------------------------------------------------------------- charts

chart_cache = {}
RANGES = {'1d': (1, 10, '1d', '5m', 5), '1w': (7, 60, '5d', '30m', 60), '1m': (31, 24, '1mo', '1d', 1440),
          '1y': (366, 24, '1y', '1d', 1440), '5y': (1830, 7, '5y', '1wk', 10080)}


async def chart(session, code, rng):
    key = (code, rng)
    hit = chart_cache.get(key)
    if hit and time.time() - hit[0] < 120:
        return hit[1]
    i = INST[code]
    days, moex_iv, y_range, y_iv, k_iv = RANGES[rng]
    bars = []
    if i['board'] in MOEX_BOARDS:
        engine, market = MOEX_BOARDS[i['board']]
        start = (datetime.now(MSK) - timedelta(days=days)).date().isoformat()
        data = await moex_get(session, f'engines/{engine}/markets/{market}/securities/{code}/candles.json', interval=moex_iv, start=0, **{'from': start})
        face = Decimal(str(i.get('face') or 100)) / 100 if i['kind'] == 'bond' else 1
        for r in rows(data, 'candles'):
            t = int(datetime.fromisoformat(r['begin']).replace(tzinfo=MSK).timestamp())
            bars.append([t] + [float(Decimal(str(r[x])) * face) for x in ('open', 'high', 'low', 'close')] + [r.get('volume')])
    elif i['board'] == 'US':
        async with session.get('https://query1.finance.yahoo.com/v8/finance/chart/' + code, params=dict(range=y_range, interval=y_iv)) as r:
            res = (await r.json(content_type=None))['chart']['result'][0]
        qv = res['indicators']['quote'][0]
        for n, t in enumerate(res.get('timestamp') or []):
            o, h, l, cl = (qv[x][n] for x in ('open', 'high', 'low', 'close'))
            if None not in (o, h, l, cl):
                bars.append([t, o, h, l, cl, (qv.get('volume') or [None]*len(qv['open']))[n]])
    else:
        pair = next((k for k, v in kraken_pairs.items() if v == code), None)
        check(pair, 'График недоступен')
        async with session.get('https://api.kraken.com/0/public/OHLC', params=dict(pair=pair, interval=k_iv, since=int(time.time()) - days * 86400)) as r:
            d = await r.json()
        for k, items in (d.get('result') or {}).items():
            if k != 'last':
                bars = [[int(t), float(o), float(h), float(l), float(cl),float(vol)] for t, o, h, l, cl, _, vol, *_ in items]
    chart_cache[key] = (time.time(), bars)
    return bars


# ---------------------------------------------------------------- web

def install(app, connect, auth):
    def run(b):
        key, u, name, _ = auth(b['auth'])
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            room = db.execute('SELECT chat FROM rooms WHERE key=?', (key,)).fetchone()
            check(room, 'Откройте /stocks из группы')
            bank.ensure(db, room[0], u, name)
            bank.collect_user(db, room[0], u, now_ts())   # Overdue debts are taken from the wallet before any new spending.
            return account(db, room[0], u, name, b, now_ts())
    session_box = {}

    async def api(request):
        try:
            b = await request.json()
            check(type(b) == dict and type(b.get('auth')) == str, 'Откройте /stocks из группы')
            if b.get('op') == 'chart':
                await asyncio.to_thread(auth, b['auth'])
                check(b.get('code') in INST and b.get('range') in RANGES, 'Проверьте инструмент')
                if 'session' not in session_box:
                    session_box['session'] = aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(total=12), headers={'User-Agent': 'Mozilla/5.0 (P28 paper exchange)'})
                result = dict(bars=await chart(session_box['session'], b['code'], b['range']))
            else:
                result = await asyncio.to_thread(run, b)
            return web.json_response(result, headers={'Cache-Control': 'no-store'}, dumps=lambda x: json.dumps(x, ensure_ascii=False, default=str))
        except (ValueError, TypeError, KeyError) as e:
            return web.json_response(dict(error=str(e) if isinstance(e, ValueError) else 'Откройте Биржу заново'), status=400)
        except aiohttp.ClientError:
            return web.json_response(dict(error='Источник данных не ответил'), status=502)

    async def feed(app):
        tasks = [asyncio.create_task(job) for job in (feeds(connect), order_worker(connect), events_worker(connect))]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if 'session' in session_box:
            await session_box['session'].close()

    async def stream(request):
        ws = web.WebSocketResponse(heartbeat=25)
        await ws.prepare(request)
        try:
            raw = await ws.receive_json(timeout=8)
            await asyncio.to_thread(auth, raw['auth'])
            last = {}
            watch = set()
            while not ws.closed:
                updates = {}
                for k in list(INST):
                    q = Q.get(k)
                    if not q:
                        continue
                    mark_ = (q.get('px'), q.get('t'), q.get('seen'), fresh(q, now_ts()))
                    if last.get(k) != mark_:
                        if k in last and (not watch or k in watch):
                            updates[k] = quote_view(k)
                        last[k] = mark_
                if updates:
                    await ws.send_json(dict(quotes=updates))
                try:
                    msg = await ws.receive(timeout=2)
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        break
                    data = json.loads(msg.data)
                    if isinstance(data.get('watch'), list):
                        watch = set(map(str, data['watch'][:300]))
                except asyncio.TimeoutError:
                    pass
        except (ValueError, TypeError, KeyError, ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            await ws.close()
        return ws

    app.router.add_get('/stock-stream', stream)
    app.cleanup_ctx.append(feed)
    app.router.add_post('/stocks-api', api)

