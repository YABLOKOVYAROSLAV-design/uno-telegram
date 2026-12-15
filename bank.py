"""P28. Group-scoped play balances, never redeemable for real money.
Mutations run inside the caller's SQLite write transaction.
"""
import json, re, time, secrets, hashlib
from datetime import datetime, timezone, timedelta
from collections import Counter
MSK=timezone(timedelta(hours=3))
WEEK=604800
FREE=-1
SEED=100000
UNITS={'poker':'Фишки','durak':'Козыри','21':'Жетоны'}
LABELS={'uno':'Уно','durak':'Дурак','poker':'Покер','21':'21','nard':'Нарды','city':'Кварталы'}
TIERS=[(0,'Silver'),(100000,'Gold'),(500000,'Platinum'),(1000000,'Black'),(5000000,'Imperial'),(10000000,'Legend')]
# Category, name, price, two palette colours. Cosmetics never change outcomes.
ITEMS={}
for group,rows in {
 'back':[('Карбон',800,'273542','060c16'),('Чёрное золото',8000,'d6ae60','120f1b'),('Северное сияние',3200,'1be2be','402481'),('Граффити',4000,'f74077','381996'),('Голография',9000,'78defa','e989cf'),('Космос',6000,'7661ef','08082a'),('Иваново 2028',2400,'cb5950','401627'),('Титан',7200,'adbed1','293444'),('Монограмма',5000,'eedfb2','172946')],
 'felt':[('Ночной город',3000,'173860','081329'),('VIP-зал',9500,'673043','1a081a'),('Станция',4600,'30316d','100d2b'),('Пентхаус',7900,'30525b','061c28'),('Яхта',8700,'0b647a','032231'),('Подземный клуб',6500,'442360','130f21'),('Минимализм',1500,'263540','151b20')],
 'frame':[('Медь',1800,'e7a57f','833e26'),('Полярная звезда',5000,'67d9ff','725cff'),('Корона',10000,'ffdc7f','b3731f')],
 'chip':[('Сапфир',2000,'39adff','143869'),('Рубин',3300,'ff5864','79082d'),('Янтарь',4000,'ffd062','ab5617')],
 'piece':[('Дирижабль',5200,'b7f4ff','16638c'),('Спутник',6600,'d8bbff','562d81'),('Дракон',8500,'c3f998','247351')],
 'fx':[('Звездопад',3400,'fff5cf','c28827'),('Салют',5400,'ec88ff','4862ee')],
 'nick':[('Мята',900,'7ffdd3','084839'),('Сирень',1500,'dbadff','4f3157')],
 'banner':[('Закат',1900,'e97859','582645'),('Лагуна',2200,'339ea1','193357')]
}.items():
    for i,(name,price,a,b) in enumerate(rows):
        ITEMS[group+str(i)]=dict(group=group,name=name,price=price,a='#'+a,b='#'+b)
def week(t):
    d=datetime.fromtimestamp(t,MSK)
    return int((d-timedelta(days=d.weekday())).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
def day(t):return datetime.fromtimestamp(t,MSK).date().isoformat()
def need(v,err='Проверь сумму'):
    if not v:raise ValueError(err)
def schema(db):
    bank_schema(db)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS b11_epoch(w INTEGER PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS b11_user(c INTEGER,u TEXT,n TEXT,card TEXT UNIQUE, safe INTEGER NOT NULL DEFAULT 0 CHECK(safe>=0),flow INTEGER NOT NULL DEFAULT 0,
        locked INTEGER NOT NULL DEFAULT 0 CHECK(locked>=0), equip TEXT DEFAULT '{}',owned TEXT DEFAULT '[]',PRIMARY KEY(c,u));
    CREATE TABLE IF NOT EXISTS b11_assets(c INTEGER,u TEXT,g TEXT,n INTEGER CHECK(n>=0),PRIMARY KEY(c,u,g));
    CREATE TABLE IF NOT EXISTS b11_tx(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,t INTEGER,w INTEGER,kind TEXT,n INTEGER,delta INTEGER,label TEXT,nonce TEXT,UNIQUE(c,u,nonce));
    CREATE INDEX IF NOT EXISTS b11_report ON b11_tx(c,u,w,kind);
    CREATE INDEX IF NOT EXISTS b11_tail ON b11_tx(c,u,id);
    CREATE TABLE IF NOT EXISTS b11_games(c INTEGER,u TEXT,g TEXT,rev INTEGER,d TEXT,w INTEGER,win INTEGER,rivals TEXT,PRIMARY KEY(c,u,g,rev));
    CREATE INDEX IF NOT EXISTS b11_season ON b11_games(w,c,u);
    CREATE TABLE IF NOT EXISTS b11_award(c INTEGER,u TEXT,reason TEXT,PRIMARY KEY(c,u,reason));
    CREATE TABLE IF NOT EXISTS b11_settled(c INTEGER,u TEXT,w INTEGER,PRIMARY KEY(c,u,w));
    CREATE TABLE IF NOT EXISTS b11_mvp(c INTEGER,w INTEGER,PRIMARY KEY(c,w));
    CREATE TRIGGER IF NOT EXISTS b11_loss AFTER UPDATE OF pay ON sp_slip
        WHEN NEW.w=-1 AND OLD.pay IS NULL AND NEW.pay < NEW.stake
        BEGIN UPDATE b11_user SET locked=max(0,locked+NEW.pay-NEW.stake) WHERE c=NEW.c AND u=NEW.u; END;
    """)
    db.execute('INSERT INTO b11_epoch SELECT ? WHERE NOT EXISTS(SELECT 1 FROM b11_epoch)',(week(time.time()),))
def ensure(db,c,u,n):
    db.execute('INSERT INTO b11_user(c,u,n,card) VALUES(?,?,?,?) ON CONFLICT(c,u) DO UPDATE SET n=excluded.n WHERE n<>excluded.n',(c,u,' '.join(n.split())[:40] or 'Игрок',secrets.token_hex(5).upper()))
def first(db,sql,*params):
    r=db.execute(sql,params).fetchone()
    return r[0] if r else 0
def total(db,c,u,w,kind):
    return first(db,'SELECT coalesce(sum(n),0) FROM b11_tx WHERE c=? AND u=? AND w=? AND kind=?',c,u,w,kind)
def balance(db,c,u,w):
    n=first(db,'SELECT coalesce(sum(coalesce(pay,0)-stake),0) FROM sp_slip WHERE c=? AND u=? AND w=?',c,u,w)
    if w==FREE:return n+first(db,'SELECT flow FROM b11_user WHERE c=? AND u=?',c,u)
    return base(db,c,u,w)+n-total(db,c,u,w,'earn')
def log(db,c,u,t,kind,n,delta,label,nonce=None,w=None):
    if delta:
        need(db.execute('UPDATE b11_user SET safe=safe+? WHERE c=? AND u=? AND safe+?>=0',(delta,c,u,delta)).rowcount,'В сейфе недостаточно игровых ₽')
    db.execute('INSERT INTO b11_tx(c,u,t,w,kind,n,delta,label,nonce) VALUES(?,?,?,?,?,?,?,?,?)',(c,u,t,w or week(t),kind,n,delta,label,nonce))
def assets(db,c,u,g,n):
    db.execute("""INSERT INTO b11_assets VALUES(?,?,?,max(0,?)) ON CONFLICT(c,u,g) DO UPDATE SET n=max(0,n+?)""",(c,u,g,n,n))
def award(db,c,u,r,t,amount,title):
    if db.execute('INSERT OR IGNORE INTO b11_award VALUES(?,?,?)',(c,u,r)).rowcount:
        log(db,c,u,t,'award',amount,amount,title)
def finish(db,c,names,players,winners,g,rev,changes=None):
    t=int(time.time());d=day(t);w=week(t)
    for u in players:
        win=int(u in winners)
        # One qualified win per opponent lineup per day counts toward MVP.
        rivals=','.join(sorted(q for q in players if q!=u))
        if not db.execute('INSERT OR IGNORE INTO b11_games VALUES(?,?,?,?,?,?,?,?)',(c,u,g,rev,d,w,win,rivals)).rowcount:continue
        ensure(db,c,u,names[u])
        if changes:
            n=changes[u]
            assets(db,c,u,g,n)
            log(db,c,u,t,'game',n,0,LABELS[g]+' · итог '+format(n,'+d'))
        if not rivals:continue
        if win and len(winners)<len(players) and g in ('uno','nard','city'):
            award(db,c,u,d+g,t,{'uno':1000,'nard':1500,'city':3000}[g],'Победа · '+LABELS[g])
        if first(db,"SELECT count(distinct g) FROM b11_games WHERE c=? AND u=? AND d=? AND rivals<>''",c,u,d)>=3:
            award(db,c,u,d+'mix',t,1000,'Три игры за день')
        if win and first(db,"SELECT count(distinct d) FROM b11_games WHERE c=? AND u=? AND g=? AND win=1 AND rivals<>''",c,u,g)>=5:
            award(db,c,u,'rare'+g,t,5000,'Победы в пять разных дней · '+LABELS[g])
def settle(db,t):
    periodic(db,t)
    # A week is swept only after all of the player's tickets have settled.
    w=week(t)
    for c,u,old,profit in db.execute("""SELECT b.c,b.u,b.w,sum(b.pay-b.stake)
        FROM sp_slip b WHERE b.w>= (SELECT min(w) FROM b11_epoch) AND b.w<?
        AND NOT EXISTS(SELECT 1 FROM b11_settled a WHERE a.c=b.c AND a.u=b.u AND a.w=b.w)
        GROUP BY b.c,b.u,b.w HAVING count(b.pay)=count(*)""",(w,)).fetchall():
        if db.execute('INSERT OR IGNORE INTO b11_settled VALUES(?,?,?)',(c,u,old)).rowcount:
            left=profit-total(db,c,u,old,'earn')
            if left>0:
                ensure(db,c,u,first(db,'SELECT n FROM sp_people WHERE c=? AND u=?',c,u) or u)
                log(db,c,u,t,'earn',left,left,'Итоги недели · '+day(old),w=old)
    for c,prev in db.execute('SELECT DISTINCT c,w FROM b11_games b WHERE w<? AND NOT EXISTS(SELECT 1 FROM b11_mvp m WHERE m.c=b.c AND m.w=b.w)',(w,)).fetchall():
        if db.execute('INSERT OR IGNORE INTO b11_mvp VALUES(?,?)',(c,prev)).rowcount:
            best=db.execute("""SELECT u,count(*) AS score FROM (SELECT DISTINCT u,d,rivals FROM b11_games
            WHERE c=? AND w=? AND win=1 AND rivals<>'') GROUP BY u HAVING count(distinct d)>=3 ORDER BY score DESC""",(c,prev)).fetchall()
            for u,score in best:
                if score==best[0][1]:award(db,c,u,'mvp'+str(prev),t,15000,'Игрок недели · '+day(prev))
def persona(db,c,u):
    row=db.execute('SELECT equip FROM b11_user WHERE c=? AND u=?',(c,u)).fetchone()
    return json.loads(row[0]) if row else {}
def wealth(db,c):
    # Aggregate once per group. Avoid one query per player while holding a write lock.
    sql="""WITH chips AS (
         SELECT a.u,8*sum(min(a.n,b.balance)) value
         FROM b11_assets a JOIN club_players b ON a.c=b.chat AND a.u=b.uid AND a.g=b.game
         WHERE a.c=? GROUP BY a.u
       ), free AS (
         SELECT u,sum(coalesce(pay,0)-stake) value FROM sp_slip WHERE c=? AND w=-1 GROUP BY u
       )
       SELECT p.u,p.n,p.safe+coalesce(v.amount,0)-coalesce(l.principal,0)+coalesce(chips.value,0)+max(0,p.flow+coalesce(free.value,0)-p.locked) AS capital
       FROM b11_user p LEFT JOIN vault_save v ON v.c=p.c AND v.u=p.u LEFT JOIN vault_loan l ON l.c=p.c AND l.u=p.u AND l.active=1 AND l.bill>strftime('%s','now') LEFT JOIN chips ON chips.u=p.u LEFT JOIN free ON free.u=p.u
       WHERE p.c=? ORDER BY capital DESC,p.u"""
    return [dict(id=u,n=n,value=value) for u,n,value in db.execute(sql,(c,c,c))]
def journal(db,c,u,before=0):
    return [dict(id=i,t=t,kind=k,n=n,delta=z,label=l) for i,t,k,n,z,l in db.execute('SELECT id,t,kind,n,delta,label FROM b11_tx WHERE c=? AND u=? AND id<? ORDER BY id DESC LIMIT 40',(c,u,before or 2**62))]
def state(db,c,u,t):
    w=week(t)
    n,card,safe,lock,equip,owned=db.execute('SELECT n,card,safe,locked,equip,owned FROM b11_user WHERE c=? AND u=?',(c,u)).fetchone()
    ranked=balance(db,c,u,w);free=balance(db,c,u,FREE)
    wallets={}
    for g in UNITS:
        r=db.execute('SELECT balance FROM club_players WHERE chat=? AND uid=? AND game=?',(c,u,g)).fetchone()
        x=r[0] if r else 10000
        wallets[g]=dict(amount=x,can=min(x,first(db,'SELECT n FROM b11_assets WHERE c=? AND u=? AND g=?',c,u,g)))
    v=vault(db,c,u,t)
    capital=max(0,safe+v['savings']-(v['loan'] or {}).get('principal',0))
    tier=sum(capital>=cut for cut,_ in TIERS)-1
    d=day(t)
    games=first(db,"SELECT count(distinct g) FROM b11_games WHERE c=? AND u=? AND d=? AND rivals<>''",c,u,d)
    progress=dict(db.execute("SELECT g,count(distinct d) FROM b11_games WHERE c=? AND u=? AND win=1 AND rivals<>'' GROUP BY g",(c,u)))
    return dict(vault=v,capital=capital,name=n,card=card,safe=safe,free=free,ranked=ranked,available=max(0,ranked-v['base']),canFree=max(0,free-lock),
      deposit=SEED-total(db,c,u,w,'deposit'),reserve=not total(db,c,u,w,'reserve') and free<100 and not first(db,'SELECT 1 FROM sp_slip WHERE c=? AND u=? AND w=-1 AND pay IS NULL',c,u),
      level=TIERS[tier][1],next=TIERS[tier+1] if tier+1<len(TIERS) else None,idx=tier,items=ITEMS,owned=json.loads(owned),equip=json.loads(equip),wallets=wallets,history=journal(db,c,u),
      rich=wealth(db,c)[:40],games=games,progress=progress,claimed=[k[len(d):] for k, in db.execute('SELECT reason FROM b11_award WHERE c=? AND u=? AND reason LIKE ?',(c,u,d+'%'))],week=w)

def transact(connect,auth,a):
    import club
    key,u,n,_=auth(a['auth'])
    op=a.get('op','view')
    with __import__('contextlib').closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        t=int(time.time());w=week(t)
        row=db.execute('SELECT chat FROM rooms WHERE key=?',(key,)).fetchone()
        need(row,'Открой /club в своей группе')
        c=row[0]
        ensure(db,c,u,n)
        collect(db,t)
        accrue(db,c,u,t)
        if op=='journal':
            before=a.get('before');need(type(before)==int and 0<before<2**62)
            return dict(history=journal(db,c,u,before))
        if op=='view':return state(db,c,u,t)
        token=a.get('nonce')
        need(isinstance(token,str) and re.fullmatch('[a-zA-Z0-9-]{12,70}',token),'Открой подтверждение заново')
        old=db.execute('SELECT kind FROM b11_tx WHERE c=? AND u=? AND nonce=?',(c,u,token)).fetchone()
        if old:
            need(old[0]==op,'Действие изменилось')
            return dict(state(db,c,u,t),receipt='Уже выполнено')
        need(a.get('week')==w,'Началась новая неделя. Обнови кошелёк')
        x=a.get('n',0);g=a.get('game');diff=0
        need(type(x)==int and 0<=x<=10**12)
        if op not in ('reserve','shop','equip'):need(x>0)
        if op in ('save','redeem','borrow','repay'):
            diff,title=change(db,c,u,t,op,x,a)
        elif op=='earn':
            need(x<=balance(db,c,u,w)-base(db,c,u,w),'Свободной прибыли уже недостаточно')
            diff=x;title='Прибыль · рейтинговый спорт'
        elif op=='deposit':
            need(x+total(db,c,u,w,op)<=SEED,'Лимит пополнения за неделю — 100 000 ₽')
            db.execute('UPDATE b11_user SET flow=flow+? WHERE c=? AND u=?',(x,c,u))
            diff=-x;title='Пополнение · свободный спорт'
        elif op=='withdraw':
            need(x<=balance(db,c,u,FREE)-first(db,'SELECT locked FROM b11_user WHERE c=? AND u=?',c,u),'Сумма недоступна. Резерв нельзя переносить в сейф')
            db.execute('UPDATE b11_user SET flow=flow-? WHERE c=? AND u=?',(x,c,u))
            diff=x;title='Из свободного спорта'
        elif op=='reserve':
            need(not total(db,c,u,w,op) and balance(db,c,u,FREE)<100 and not first(db,'SELECT 1 FROM sp_slip WHERE c=? AND u=? AND w=-1 AND pay IS NULL',c,u),'Резерв недоступен')
            x=5000
            db.execute('UPDATE b11_user SET flow=flow+?,locked=locked+? WHERE c=? AND u=?',(x,x,c,u))
            title='Резерв · +5 000 ₽ на свободный счёт'
        elif op in ('buy','sell'):
            need(isinstance(g,str) and g in UNITS)
            raw=first(db,'SELECT body FROM club_tables WHERE chat=? AND game=?',c,g)
            table=json.loads(raw) if raw else {}
            need(not(u in table.get('ps',[]) and table.get('phase')=='game'),'Обмен доступен между партиями')
            club.account(db,c,g,u,n)
            mult=1 if op=='buy' else -1
            if op=='sell':
                need(x<=first(db,'SELECT n FROM b11_assets WHERE c=? AND u=? AND g=?',c,u,g),'Доступны только новые выигрыши и купленные фишки')
                need(u not in table.get('ready',[]),'Сначала отмени готовность')
            if a.get('short') is not None:
                need(op=='buy' and table.get('phase')=='lobby' and table.get('rev')==a['short'] and
                    x==table['stake']*table.get('series10',1)-club.wallet(db,c,g,u)[0],'Взнос изменился. Вернись в лобби')
            diff=(-10 if mult==1 else 8)*x
            club.transfer(db,c,g,u,mult*x)
            assets(db,c,u,g,mult*x)
            title=UNITS[g]+' · '+format(mult*x,'+d')
        elif op in ('shop','equip'):
            item=a.get('item')
            need(isinstance(item,str) and item in ITEMS,'Предмет недоступен')
            owned,equip=map(json.loads,db.execute('SELECT owned,equip FROM b11_user WHERE c=? AND u=?',(c,u)).fetchone())
            it=ITEMS[item];cat=it['group']
            if op=='shop':
                need(item not in owned,'Уже в коллекции')
                owned.append(item);diff=-it['price'];title='Покупка · '+it['name']
            else:
                need(item in owned,'Сначала открой предмет')
                title='Стиль · '+it['name']
            if equip.get(cat)==item:del equip[cat]
            else:equip[cat]=item
            db.execute('UPDATE b11_user SET equip=?,owned=? WHERE c=? AND u=?',(json.dumps(equip),json.dumps(owned),c,u))
        else:raise ValueError('Неизвестная операция')
        log(db,c,u,t,op,x,diff,title,token)
        return dict(state(db,c,u,t),receipt=title)

def leaders(db,c,days=0):
    since=day(int(time.time())-(days-1)*86400) if days else ''
    ranks=Counter();games=Counter();names={}
    for table in ('album','club_archive'):
        for raw, in db.execute('SELECT body FROM '+table+' WHERE chat=? AND day>=?',(c,since)):
            v=json.loads(raw);names.update(v['names'])
            for q in v.get('ps',v['names']):games[q]+=1
            for q in (v.get('winners') or (v.get('places',[])[:1] if table=='album' else [])):ranks[q]+=1
    return [(names.get(q,q),ranks[q],games[q]) for q in sorted(games,key=lambda q:(-ranks[q],-games[q],q))][:25]


# Club 11.1. All amounts are whole game rubles. Rates in basis points.
DAY=86400
DEN=365*DAY*10000

def bank_schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS vault_rates(d TEXT PRIMARY KEY, bp INTEGER);
    INSERT OR IGNORE INTO vault_rates VALUES('2026-12-15',1400);
    CREATE TABLE IF NOT EXISTS vault_save(c INTEGER,u TEXT,amount INTEGER CHECK(amount>=0),
        stamp INTEGER,carry INTEGER,PRIMARY KEY(c,u));
    CREATE TABLE IF NOT EXISTS vault_loan(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,started INTEGER,
        stamp INTEGER,due INTEGER,bill INTEGER,bp INTEGER,principal INTEGER,carry INTEGER,
        charge INTEGER CHECK(charge BETWEEN 0 AND 100000),active INTEGER);
    CREATE UNIQUE INDEX IF NOT EXISTS vault_live ON vault_loan(c,u) WHERE active=1;
    CREATE INDEX IF NOT EXISTS vault_bill ON vault_loan(c,u,bill);
    """)

def read_rates(html,t):
    from html import unescape
    out={}
    for row in re.split(r'</tr\s*>',html,flags=re.I):
        line=' '.join(unescape(re.sub('<[^>]*>',' ',row)).split())
        m=re.search(r'(\d\d\.\d\d\.\d{4})\s+(\d{1,3})[,.](\d\d)\s*%?$',line)
        if not m:continue
        d=datetime.strptime(m[1],'%d.%m.%Y').date().isoformat()
        bp=int(m[2])*100+int(m[3])
        if 0<=bp<=10000 and d<=day(t):out[d]=bp
    if not out:raise ValueError('CBR table unavailable')
    return out

def rate_worker(connect):
    from urllib.request import urlopen
    from contextlib import closing
    while True:
        try:
            with closing(connect()) as db:
                last=db.execute('SELECT max(d) FROM vault_rates').fetchone()[0]
            t=int(time.time())
            start=min(last,day(t-14*DAY))
            url='https://www.cbr.ru/hd_base/KeyRate/?UniDbQuery.Posted=True&UniDbQuery.From='+'.'.join(start.split('-')[::-1])+'&UniDbQuery.To='+'.'.join(day(t).split('-')[::-1])
            with urlopen(url,timeout=10) as response:
                rates=read_rates(response.read(4000000).decode('utf-8','replace'),t)
            with closing(connect()) as db,db:
                db.executemany('INSERT OR REPLACE INTO vault_rates VALUES(?,?)',rates.items())
            print('CBR rate updated',max(rates),rates[max(rates)],flush=True)
            time.sleep(3600)
        except Exception as e:
            print('CBR cached rate in use',type(e).__name__,flush=True)
            time.sleep(900)

def rate(db,t):
    return db.execute('SELECT d,bp FROM vault_rates WHERE d<=? ORDER BY d DESC LIMIT 1',(day(t),)).fetchone() or ('',None)

def midnight(d):
    return int(datetime.fromisoformat(d).replace(tzinfo=MSK).timestamp())

def accrue(db,c,u,t):
    row=db.execute('SELECT amount,stamp,carry FROM vault_save WHERE c=? AND u=?',(c,u)).fetchone()
    if not row or not row[0] or row[1]>=t:return
    amount,stamp,units=row
    _,bp=rate(db,stamp)
    if bp is None:return
    for date,new in db.execute('SELECT d,bp FROM vault_rates WHERE d>? AND d<=? ORDER BY d',(day(stamp),day(t))):
        end=midnight(date)
        units+=amount*max(0,bp-150)*(end-stamp)
        stamp,bp=end,new
    paid,carry=divmod(units+amount*max(0,bp-150)*(t-stamp),DEN)
    db.execute('UPDATE vault_save SET stamp=?,carry=? WHERE c=? AND u=?',(t,carry,c,u))
    if paid:log(db,c,u,t,'yield',paid,paid,'Проценты по вкладу')

def base(db,c,u,w):
    # The scheduled charge also applies to the first read after a restart,
    # even if the maintenance job hasn't run yet.
    return SEED-first(db,'SELECT coalesce(sum(charge),0) FROM vault_loan WHERE c=? AND u=? AND bill=?',c,u,w)

def collect(db,t):
    for i,c,u,bill,n in db.execute('SELECT id,c,u,bill,charge FROM vault_loan WHERE active=1 AND bill<=?',(t,)).fetchall():
        if db.execute('UPDATE vault_loan SET active=0 WHERE id=? AND active=1',(i,)).rowcount:
            log(db,c,u,bill,'offset',n,0,'Кредит и проценты · из лимита '+day(bill)+' удержано '+str(n)+' ₽',w=bill)

def periodic(db,t):
    collect(db,t)
    start=midnight(day(t))
    for c,u in db.execute('SELECT c,u FROM vault_save WHERE amount>0 AND stamp<?',(start,)).fetchall():
        accrue(db,c,u,start)

def loan(db,c,u,t):
    row=db.execute('SELECT id,stamp,due,bill,bp,principal,carry,charge FROM vault_loan WHERE c=? AND u=? AND active=1',(c,u)).fetchone()
    if not row:return None
    i,stamp,due,bill,bp,p,r,z=row
    units=r+p*bp*max(0,min(t,due)-stamp)
    return dict(id=i,due=due,bill=bill,bp=bp,principal=p,units=units,owed=p+(units+DEN//2)//DEN,charge=z)

def vault(db,c,u,t):
    date,bp=rate(db,t)
    fresh=bool(date and t-midnight(date)<15*DAY)
    existing=loan(db,c,u,t)
    cap=SEED*DEN//(DEN+((bp or 0)+150)*WEEK) if fresh and not existing else 0
    return dict(weekBill=week(t+WEEK-1)+WEEK,asof=date,bp=bp,fresh=fresh,cap=cap,loan=existing,now=t,base=base(db,c,u,week(t)),
        savings=first(db,'SELECT amount FROM vault_save WHERE c=? AND u=?',c,u),
        income=first(db,"SELECT coalesce(sum(n),0) FROM b11_tx WHERE c=? AND u=? AND kind='yield'",c,u))

def change(db,c,u,t,op,x,a):
    v=vault(db,c,u,t)
    if op in ('save','borrow'):
        need(v['fresh'],'Ожидаем обновления ставки ЦБ')
        need(a.get('bp')==v['bp'],'Ставка изменилась. Обнови условия')
    if op in ('save','redeem'):
        delta=-x if op=='save' else x
        need(v['savings']>=delta,'На вкладе недостаточно средств')
        db.execute("""INSERT INTO vault_save VALUES(?,?,?,?,0) ON CONFLICT(c,u)
                   DO UPDATE SET amount=excluded.amount,stamp=excluded.stamp""",(c,u,v['savings']-delta,t))
        return delta,('Пополнение вклада' if delta<0 else 'Со вклада в сейф')
    if op=='borrow':
        need(not v['loan'] and x<=v['cap'],'Уже есть кредит или сумма выше лимита')
        bp=v['bp']+150
        due=t+WEEK
        bill=week(due-1)+WEEK
        need(a.get('weekBill')==bill,'Обнови график кредита')
        charge=x+(x*bp*WEEK+DEN//2)//DEN
        db.execute('INSERT INTO vault_loan VALUES(NULL,?,?,?,?,?,?,?,?,?,?,1)',(c,u,t,t,due,bill,bp,x,0,charge))
        return x,'Кредит на 7 дней · до '+day(due)
    q=v['loan']
    need(q and q['id']==a.get('loanId'),'Обнови данные кредита')
    need(not a.get('full') or x==q['owed'],'Обнови сумму полного погашения')
    need(x<=q['owed'],'Сумма превышает долг')
    # Pay accrued whole units of interest first. Keep the fractional remainder.
    p=q['principal']
    accrued=q['units']
    if x==q['owed']:
        p=accrued=0
    else:
        paid=min(accrued//DEN,x)
        accrued-=paid*DEN
        p-=x-paid
    charge=p+(accrued+p*q['bp']*max(0,q['due']-t)+DEN//2)//DEN
    db.execute('UPDATE vault_loan SET principal=?,carry=?,stamp=?,charge=?,active=? WHERE id=?',
               (p,accrued,t,charge,int(charge>0),q['id']))
    return -x,'Кредит погашен' if not charge else 'Частичное погашение кредита'
