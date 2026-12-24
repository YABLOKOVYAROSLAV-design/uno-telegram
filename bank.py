"""P28. Group-scoped play balances, never redeemable for real money.
Mutations run inside the caller's SQLite write transaction.
"""
import economy
import json, re, sqlite3, time, secrets, hashlib
from datetime import datetime, timezone, timedelta
from collections import Counter
MSK=timezone(timedelta(hours=3))
WEEK=604800
FREE=-1
SEED=100000
# Before 13.0 durak, poker and 21 had their own currencies; now every table plays in wallet rubles.
UNITS={'poker':'Фишки','durak':'Козыри','21':'Жетоны'}
DAILY=1000
RAKE=2  # percent of what a winner takes from a table, goes to the club fund
LOAN_FEE=1  # percent of a loan between players, paid by the borrower when the loan starts, to the fund
PENALTY=5   # percent of a credit or loan collected after its due date, to the fund
# Club 37 overdue debts (bank credit, loans between players, unpaid wealth tax). After the due date the debt
# keeps costing: PENALTY % once for a loan, then LATE_BP of the unpaid rest for every full day, never more
# than LATE_CAP % of what was owed on the due date. Fines go to the club fund and are owed even with an empty
# wallet; they are collected after the debts themselves.
LATE_BP=100  # basis points a day: 1 %
LATE_CAP=30  # percent of the amount owed on the due date, all fines of one debt together
OVERDUE_RULES=('После срока долг не замирает: сразу штраф 5 % по кредиту или займу, затем пени 1 % в день от остатка, '
    'всего не больше 30 % суммы на дату срока. Долг и пени списываются автоматически из кошелька, затем со вклада, '
    'и из каждого нового поступления: сначала займы игрокам, потом кредит, налог и пени. '
    'Пока есть просрочка, нельзя брать кредит или заём, давать в долг, пополнять вклад и покупать оформление.')
TAX_NOTE=('Налог считается раз в неделю, в понедельник 00:00 МСК, с капитала клуба: кошелёк, вклад, деньги на столах, '
    'в купонах и прогнозах, биржа, доли бизнеса и выданные займы минус основной долг по кредиту, займам и ломбарду. '
    'Списывается из кошелька, затем со вклада; что не хватило, становится долгом по налогу с пени 1 % в день.')
SPORT_FEE=2 # percent of the profit of a winning coupon, on the part staked from the wallet, to the fund
TAX=[(100000,1),(300000,2)]  # weekly: 1% of capital above 100 000, 2% above 300 000
LABELS={'uno':'Уно','durak':'Дурак','poker':'Покер','21':'21','nard':'Нарды','city':'Кварталы','mafia':'Мафия','bag':'Мешок','duel':'Снежная дуэль'}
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
    import season
    bank_schema(db)
    economy.schema(db)
    season.schema(db)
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
    """)
    schema12(db)
    schema13(db)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS b11_fund(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,t INTEGER,kind TEXT,n INTEGER,label TEXT);
    CREATE INDEX IF NOT EXISTS b11_fund_c ON b11_fund(c,id);
    CREATE TABLE IF NOT EXISTS b11_taxweek(c INTEGER,w INTEGER,PRIMARY KEY(c,w));
    CREATE TABLE IF NOT EXISTS overdue39(c INTEGER,u TEXT,kind TEXT,ref INTEGER,due INTEGER,base INTEGER,
        rest INTEGER NOT NULL DEFAULT 0 CHECK(rest>=0),days INTEGER NOT NULL DEFAULT 0,fine INTEGER NOT NULL DEFAULT 0,
        fine_paid INTEGER NOT NULL DEFAULT 0 CHECK(fine_paid<=fine),done INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(c,u,kind,ref));
    CREATE INDEX IF NOT EXISTS overdue39_open ON overdue39(done,c,u);
    """)
    db.execute('INSERT INTO b11_epoch SELECT ? WHERE NOT EXISTS(SELECT 1 FROM b11_epoch)',(week(time.time()),))
    schema35(db)
    schema36(db)
def schema36(db):
    """The 35 top-up took any football profit the week had already paid as if it came from the old coupons.
    That shorted players whose week paid out before those coupons settled and overpaid those whose did not.
    Replay each such week under the current rule (wallet-part profit straight to the wallet, the freebet part
    through the week's account, swept at the moments it really was) and settle the difference once."""
    try:
        weeks=db.execute("""SELECT DISTINCT b.c,b.u,b.w FROM b11_tx x JOIN sp_slip b
            ON x.c=b.c AND x.u=b.u AND x.label='Прибыль купона №'||b.id||' · доплата'""").fetchall()
    except sqlite3.OperationalError:
        return
    if not db.execute('INSERT OR IGNORE INTO migrated12 VALUES(36)').rowcount:
        return
    t=int(time.time())
    for c,u,w in weeks:
        d=replay_gap(db,c,u,w,t)
        if d>0:
            log(db,c,u,t,'return',d,d,FIXED[0],w=w)
        elif d<0:
            n=min(-d,first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u))
            if n:log(db,c,u,t,'return',n,-n,FIXED[1],w=w)
FIXED=('Прибыль купонов · исправление доплаты','Исправление доплаты · прибыль уже была выплачена')
def replay_gap(db,c,u,w,now):
    """What the player should have received for the week's coupons minus what they did receive."""
    slips=db.execute("""SELECT b.id,b.t,b.done,b.stake,b.pay,coalesce(f.own,0),coalesce(f.legacy,0) FROM sp_slip b
        LEFT JOIN fund12 f ON f.id=b.id WHERE b.c=? AND b.u=? AND b.w=?""",(c,u,w)).fetchall()
    def gain(s,pay,own,legacy):return 0 if legacy else max(0,pay-s)*own//s
    def account(at):
        n=0
        for i,placed,done,s,pay,own,legacy in slips:
            if placed>at:continue
            if pay is not None and done is not None and done<=at:
                n+=pay-s+own-((pay if legacy else min(own,pay))+gain(s,pay,own,legacy))
            else:n+=own-s
        return n
    earns=db.execute("SELECT t,n FROM b11_tx WHERE c=? AND u=? AND w=? AND kind='earn' ORDER BY t",(c,u,w)).fetchall()
    swept=0
    for at in [x for x,_ in earns]+[now]:
        swept+=max(0,account(at)-swept)
    owed=swept+sum(gain(s,pay,own,legacy) for i,placed,done,s,pay,own,legacy in slips if pay is not None)
    got=sum(n for _,n in earns)+first(db,"""SELECT coalesce(sum(x.delta),0) FROM b11_tx x JOIN sp_slip b ON x.c=b.c AND x.u=b.u
        AND x.label IN ('Прибыль купона №'||b.id,'Прибыль купона №'||b.id||' · доплата') WHERE b.c=? AND b.u=? AND b.w=?""",c,u,w)
    got+=first(db,'SELECT coalesce(sum(delta),0) FROM b11_tx WHERE c=? AND u=? AND w=? AND label IN (?,?)',c,u,w,*FIXED)
    return owed-got
def schema35(db):
    """Coupons settled before the profit on the wallet part was paid at once got only their stake back;
    the profit stayed in the week's account, where freebet losses and open coupons could eat it.
    Pay that profit now, minus whatever of it the week already paid out as 'earn'."""
    try:
        rows=db.execute("""SELECT b.id,b.c,b.u,b.w,b.stake,b.pay,f.own FROM sp_slip b JOIN fund12 f ON f.id=b.id
            WHERE b.pay>b.stake AND f.own>0 AND coalesce(f.legacy,0)=0 AND f.returned=min(f.own,b.pay)
            AND NOT EXISTS(SELECT 1 FROM b11_tx x WHERE x.c=b.c AND x.u=b.u AND x.label IN ('Прибыль купона №'||b.id,'Прибыль купона №'||b.id||' · доплата'))
            ORDER BY b.id""").fetchall()
    except sqlite3.OperationalError:
        return   # football tables are not there yet: try again on the next start
    if not db.execute('INSERT OR IGNORE INTO migrated12 VALUES(35)').rowcount:
        return
    t=int(time.time())
    paid={}
    for sid,c,u,w,s,pay,own in rows:
        gain=(pay-s)*own//s
        k=(c,u,w)
        if k not in paid:paid[k]=total(db,c,u,w,'earn')
        rest=weekly(db,c,u,w)-base(db,c,u,w)+paid[k]   # the week's result before anything was swept
        covered=max(0,paid[k]-max(0,rest-gain))         # 'earn' that already came out of this profit
        paid[k]-=covered
        db.execute('UPDATE fund12 SET returned=returned+? WHERE id=?',(gain,sid))
        if gain>covered:
            log(db,c,u,t,'return',gain-covered,gain-covered,'Прибыль купона №'+str(sid)+' · доплата')
def ensure(db,c,u,n):
    new = not first(db,"SELECT 1 FROM b11_user WHERE c=? AND u=?",c,u)
    db.execute('INSERT INTO b11_user(c,u,n,card) VALUES(?,?,?,?) ON CONFLICT(c,u) DO UPDATE SET n=excluded.n WHERE n<>excluded.n',(c,u,' '.join(n.split())[:40] or 'Игрок',secrets.token_hex(5).upper()))
    if new and economy.started(db,c):economy.join(db,c,u,int(time.time()))
def first(db,sql,*params):
    r=db.execute(sql,params).fetchone()
    return r[0] if r else 0
def total(db,c,u,w,kind):
    return first(db,'SELECT coalesce(sum(n),0) FROM b11_tx WHERE c=? AND u=? AND w=? AND kind=?',c,u,w,kind)
def balance(db,c,u,w):
    return weekly(db,c,u,w)+first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u)
def log(db,c,u,t,kind,n,delta,label,nonce=None,w=None):
    if delta:
        need(db.execute('UPDATE b11_user SET safe=safe+? WHERE c=? AND u=? AND safe+?>=0',(delta,c,u,delta)).rowcount,'В кошельке недостаточно игровых ₽')
    if delta or kind in ('offset','peer_offset'):provenance(db,c,u,kind,delta)
    db.execute('INSERT INTO b11_tx(c,u,t,w,kind,n,delta,label,nonce) VALUES(?,?,?,?,?,?,?,?,?)',(c,u,t,w or week(t),kind,n,delta,label,nonce))
def assets(db,c,u,g,n):
    db.execute("""INSERT INTO b11_assets VALUES(?,?,?,max(0,?)) ON CONFLICT(c,u,g) DO UPDATE SET n=max(0,n+?)""",(c,u,g,n,n))
def daily(db,c,u,t):
    """The first visit of a Moscow day adds DAILY rubles to the wallet."""
    if economy.started(db,c):return economy.visit(db,c,u,t)
    award(db,c,u,day(t)+'daily',t,DAILY,'Бонус дня')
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
        if not rivals:continue
        if win and len(winners)<len(players) and g in ('uno','nard','city','mafia'):
            wins=economy.WINS if economy.started(db,c) else {'uno':1000,'nard':1500,'city':3000,'mafia':1500}
            award(db,c,u,d+g,t,wins[g],'Победа · '+LABELS[g])
        if first(db,"SELECT count(distinct g) FROM b11_games WHERE c=? AND u=? AND d=? AND rivals<>''",c,u,d)>=3:
            award(db,c,u,d+'mix',t,1000,'Три игры за день')
        if win and first(db,"SELECT count(distinct d) FROM b11_games WHERE c=? AND u=? AND g=? AND win=1 AND rivals<>''",c,u,g)>=5:
            award(db,c,u,'rare'+g,t,5000,'Победы в пять разных дней · '+LABELS[g])
    import season   # Новогодний сезон: snowflakes, pass, tree and tasks for the finished match (idempotent per match)
    season.match(db,c,g,rev,players,winners,t)
def settle(db,t):
    periodic(db,t)
    tax_week(db,t)
    economy.maintenance(db,t)
    collect(db,t)
    # A week is swept only after all of the player's tickets have settled.
    w=week(t)
    for c,u,old,profit in db.execute("""SELECT b.c,b.u,b.w,sum(b.pay-b.stake)
        FROM sp_slip b WHERE NOT EXISTS(SELECT 1 FROM economy37 WHERE c=b.c) AND b.w>= (SELECT min(w) FROM b11_epoch) AND b.w<?
        AND NOT EXISTS(SELECT 1 FROM b11_settled a WHERE a.c=b.c AND a.u=b.u AND a.w=b.w)
        GROUP BY b.c,b.u,b.w HAVING count(b.pay)=count(*)""",(w,)).fetchall():
        if db.execute('INSERT OR IGNORE INTO b11_settled VALUES(?,?,?)',(c,u,old)).rowcount:
            left=weekly(db,c,u,old)-base(db,c,u,old)
            if left>0:
                ensure(db,c,u,first(db,'SELECT n FROM sp_people WHERE c=? AND u=?',c,u) or u)
                log(db,c,u,t,'earn',left,left,'Итоги недели · '+day(old),w=old)
    for c,prev in db.execute('SELECT DISTINCT c,w FROM b11_games b WHERE w<? AND NOT EXISTS(SELECT 1 FROM b11_mvp m WHERE m.c=b.c AND m.w=b.w)',(w,)).fetchall():
        if db.execute('INSERT OR IGNORE INTO b11_mvp VALUES(?,?)',(c,prev)).rowcount:
            best=db.execute("""SELECT u,count(*) AS score FROM (SELECT DISTINCT u,d,rivals FROM b11_games
            WHERE c=? AND w=? AND win=1 AND rivals<>'') GROUP BY u HAVING count(distinct d)>=3 ORDER BY score DESC,count(distinct d) DESC,u""",(c,prev)).fetchall()
            if economy.started(db,c):
                for i,(u,score) in enumerate(best[:2]):
                    award(db,c,u,'mvp'+str(prev),t,(30000,15000)[i],f'Игрок недели · {i+1} место · '+day(prev))
                continue
            for u,score in best:
                if score==best[0][1]:award(db,c,u,'mvp'+str(prev),t,15000,'Игрок недели · '+day(prev))
def portfolio(db,c,u):
    """Whole rubles on the exchange account. stocks.py replaces this at import."""
    return 0
def business(db,c,u):
    """(value of business shares, pawnshop debt) in rubles. business.py replaces this at import."""
    return 0,0
def rake(paid,fee):
    """Club commission on a table payout: RAKE% of what the player takes, never more than the profit."""
    return max(0,min(paid-fee,paid*RAKE//100))
def to_fund(db,c,u,t,kind,n,label):
    if n>0:db.execute('INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?,?,?,?,?,?)',(c,u,t,kind,n,label))
def fund_total(db,c):
    return first(db,'SELECT coalesce(sum(n),0) FROM b11_fund WHERE c=?',c)
def capital_parts(db,c,u,play=None):
    """The club capital of one player, part by part, exactly as the wallet screen shows it:
    every ruble the player holds anywhere, plus money lent to other players, minus the principal of
    what they borrowed (bank credit, loans from players, the pawnshop) and minus unpaid tax and fines."""
    play=play or ingame(db,c,u)
    safe,savings,principal=db.execute("""SELECT p.safe,coalesce(v.amount,0),coalesce(l.principal,0) FROM b11_user p
        LEFT JOIN vault_save v ON v.c=p.c AND v.u=p.u LEFT JOIN vault_loan l ON l.c=p.c AND l.u=p.u AND l.active=1
        WHERE p.c=? AND p.u=?""",(c,u)).fetchone() or (0,0,0)
    net=first(db,"""SELECT coalesce(sum(CASE WHEN lender=? THEN 1 ELSE -1 END*min(amount,owed)),0) FROM peer12
        WHERE c=? AND status='live' AND (lender=? OR borrower=?)""",u,c,u,u)
    parts=dict(wallet=safe,savings=savings,tables=play['tables'],sport=play['sport'],forecasts=play['forecasts'],invest=play['invest'],
        business=play['business'],peers=net,bank_debt=-principal,pawn_debt=-business(db,c,u)[1])
    owe=liabilities(db,c,u)
    if owe:parts['overdue']=-owe
    return parts
def taxable(db,c,u):
    """The wealth tax base: the player's whole club capital (see capital_parts), never below zero.
    Coupons, forecasts, table stakes, loans given, businesses and stocks all count; borrowed money does not."""
    return max(0,sum(capital_parts(db,c,u).values()))
def wealth_tax(capital,cuts=TAX):
    out=0
    for i,(cut,pct) in enumerate(cuts):
        top=cuts[i+1][0] if i+1<len(cuts) else None
        part=max(0,(min(capital,top) if top else capital)-cut)
        out+=part*pct//100
    return out
def take(db,c,u,t,kind,n,label):
    """Up to n rubles from the wallet, then from the deposit (with its interest accrued first). Returns the sum taken."""
    if n<=0:return 0
    accrue(db,c,u,t)
    wallet=min(n,first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u))
    if wallet:log(db,c,u,t,kind,wallet,-wallet,label)
    rest=min(n-wallet,first(db,'SELECT amount FROM vault_save WHERE c=? AND u=?',c,u))
    if rest:
        db.execute('UPDATE vault_save SET amount=amount-? WHERE c=? AND u=?',(rest,c,u))
        log(db,c,u,t,kind,rest,0,label+' · со вклада '+str(rest)+' ₽')
    return wallet+rest
def tax_week(db,t):
    """Each Monday (Moscow) every player pays the wealth tax into the club fund, once per week.
    The first run in a group only marks the week, so the tax starts from the next Monday.
    The base is the whole club capital. The wallet pays first, then the deposit; the rest becomes a tax debt
    that is collected from later income (see collect_user) and costs LATE_BP a day until paid."""
    w=week(t)
    for c, in db.execute('SELECT DISTINCT c FROM b11_user').fetchall():
        started=first(db,'SELECT count(*) FROM b11_taxweek WHERE c=?',c)
        if not db.execute('INSERT OR IGNORE INTO b11_taxweek VALUES(?,?)',(c,w)).rowcount or not started:continue
        cuts=economy.TAX if economy.started(db,c) else TAX
        for u, in db.execute('SELECT u FROM b11_user WHERE c=?',(c,)).fetchall():
            accrue(db,c,u,t)
            n=wealth_tax(taxable(db,c,u),cuts)
            if not n:continue
            label='Налог на богатство · неделя с '+day(w)
            paid=take(db,c,u,t,'tax',n,label)
            to_fund(db,c,u,t,'tax',paid,label)
            if n>paid:
                db.execute('INSERT OR IGNORE INTO overdue39(c,u,kind,ref,due,base,rest) VALUES(?,?,?,?,?,?,?)',(c,u,'tax',w,t,n-paid,n-paid))
                log(db,c,u,t,'taxdebt',n-paid,0,'Долг по налогу · неделя с '+day(w)+' · '+str(n-paid)+' ₽')
def persona(db,c,u):
    row=db.execute('SELECT equip FROM b11_user WHERE c=? AND u=?',(c,u)).fetchone()
    return json.loads(row[0]) if row else {}
def wealth(db,c):
    # Aggregate once per group. Avoid one query per player while holding a write lock.
    sql="""WITH net AS (
         SELECT u,sum(x) value FROM (
           SELECT lender u,min(owed,amount) x FROM peer12 WHERE c=? AND status='live'
           UNION ALL SELECT borrower,-min(owed,amount) FROM peer12 WHERE c=? AND status='live'
         ) GROUP BY u
       )
       SELECT p.u,p.n,p.safe+coalesce(v.amount,0)-coalesce(l.principal,0)+coalesce(net.value,0) AS capital
       FROM b11_user p LEFT JOIN vault_save v ON v.c=p.c AND v.u=p.u LEFT JOIN vault_loan l ON l.c=p.c AND l.u=p.u AND l.active=1 LEFT JOIN net ON net.u=p.u
       WHERE p.c=? ORDER BY capital DESC,p.u"""
    rows=[dict(id=u,n=n,value=value+ingame(db,c,u)['total']-business(db,c,u)[1]-liabilities(db,c,u)) for u,n,value in db.execute(sql,(c,c,c))]
    return sorted(rows,key=lambda x:(-x['value'],x['id']))
def ingame(db,c,u):
    """Rubles on a table, a football coupon, a forecast, the exchange account or business shares right now."""
    sport=first(db,"""SELECT coalesce(sum(f.own-f.returned),0) FROM fund12 f JOIN sp_slip b ON b.id=f.id
        WHERE b.c=? AND b.u=? AND b.pay IS NULL AND f.legacy=0""",c,u)
    try:forecasts=first(db,"SELECT coalesce(sum(stake),0) FROM pm_bet WHERE c=? AND u=? AND pay IS NULL",c,u)
    except Exception:forecasts=0
    tables=0
    try:rows=db.execute("SELECT body FROM club_tables WHERE chat=? AND game IN ('durak','poker','21','bag')",(c,)).fetchall()
    except Exception:rows=[]
    for raw, in rows:
        s=json.loads(raw)
        if s.get('phase')=='game' and u in s.get('ps',[]):
            if not s.get('tour'):tables+=s.get('_fees11',{}).get(u,s.get('stake',0)*s.get('series10',1))
    try:tables+=first(db,"SELECT coalesce(sum(CASE WHEN a=? THEN stake ELSE 0 END)+sum(CASE WHEN b=? AND status IN ('ready','live') THEN stake ELSE 0 END),0) FROM season_duel WHERE c=? AND status IN ('open','ready','live') AND (a=? OR b=?)",u,u,c,u,u)
    except Exception:pass   # Снежная дуэль: stakes held in escrow
    invest=portfolio(db,c,u)
    biz=business(db,c,u)[0]
    return dict(sport=sport,forecasts=forecasts,tables=tables,invest=invest,business=biz,total=sport+forecasts+tables+invest+biz)
def journal(db,c,u,before=0):
    return [dict(id=i,t=t,kind=k,n=n,delta=z,label=l) for i,t,k,n,z,l in db.execute('SELECT id,t,kind,n,delta,label FROM b11_tx WHERE c=? AND u=? AND id<? ORDER BY id DESC LIMIT 40',(c,u,before or 2**62))]
def repayment_schedule(vault_state, peer_state, now, pawn_loans=()):
    """Display-only calendar. Amounts come from the same contracts used by collection.
    No projected event changes balances; incoming and outgoing are distinct.
    """
    out=[]
    q=vault_state.get('loan')
    if q:
        out.append(dict(kind='bank',id=q['id'],direction='out',due=q['due'],bill=q['bill'],now=q['owed'],amount=q['charge']))
    for q in peer_state.get('deals',[]):
        if q['status']!='live':continue
        out.append(dict(kind='peer',id=q['id'],direction='in' if q['out'] else 'out',other=q['other'],
                        due=q['due'],bill=q['bill'],now=q['owed'],amount=q['owed']))
    for q in pawn_loans:
        if q['status'] not in ('live','overdue'):continue
        out.append(dict(kind='pawn',id=q['id'],direction='out',due=q['due'],bill=None,
                        now=q['owed']-q['paid'],amount=q['owed']-q['paid']))
    return sorted((dict(q,overdue=now>=q['due']) for q in out),key=lambda q:(q['due'],q['kind'],q['id']))


def pawn_schedule(db,c,u):
    # The bank module is also used in standalone fixtures without a business database.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pawn_loan'").fetchone():return []
    return [dict(id=i,owed=owed,paid=paid,due=due,status=status) for i,owed,paid,due,status in db.execute(
        "SELECT id,owed,paid,due,status FROM pawn_loan WHERE c=? AND u=? AND status IN ('live','overdue')",(c,u))]


def state(db,c,u,t):
    w=week(t)
    n,card,safe,lock,equip,owned=db.execute('SELECT n,card,safe,locked,equip,owned FROM b11_user WHERE c=? AND u=?',(c,u)).fetchone()
    p=peers(db,c,u,t)
    v=vault(db,c,u,t)
    play=ingame(db,c,u)
    pawn=business(db,c,u)[1]
    debt=contract(db,c,u)[1]+pawn
    parts=capital_parts(db,c,u,play)
    capital=max(0,sum(parts.values()))
    late=overdue_view(db,c,u,t)
    tier=sum(capital>=cut for cut,_ in TIERS)-1
    d=day(t)
    games=first(db,"SELECT count(distinct g) FROM b11_games WHERE c=? AND u=? AND d=? AND rivals<>''",c,u,d)
    progress=dict(db.execute("SELECT g,count(distinct d) FROM b11_games WHERE c=? AND u=? AND win=1 AND rivals<>'' GROUP BY g",(c,u)))
    club37=economy.summary(db,c,u,t)
    import season
    return dict(season=season.missions(db,c,u,t),economy=club37,vault=v,capital=capital,capital_parts=parts,repayment=repayment_schedule(v,p,t,pawn_schedule(db,c,u)),name=n,card=card,safe=safe,balance=balance(db,c,u,w),freebet=weekly(db,c,u,w),ingame=play,debt=debt,
      lendable=0 if debt or late['total'] else safe,peers=p,daily=economy.VISIT if club37 else DAILY,fund=fund_total(db,c),tax=wealth_tax(capital,economy.TAX if economy.started(db,c) else TAX),taxbase=capital,taxnote=TAX_NOTE,overdue=late,rake=RAKE,taxcuts=economy.TAX if club37 else TAX,
      level=TIERS[tier][1],next=TIERS[tier+1] if tier+1<len(TIERS) else None,idx=tier,items=ITEMS,owned=json.loads(owned),equip=json.loads(equip),history=journal(db,c,u),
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
        sweep(db,c,u,t)
        daily(db,c,u,t)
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
        if op not in ('shop','equip'):need(x>0)
        need(op not in ('buy','sell'),'Игровые валюты заменены кошельком: за столами играют на ₽')
        if op in ('save','redeem','borrow','repay'):
            diff,title=change(db,c,u,t,op,x,a)
        elif op in ('offer','cancel','decline','accept','peerpay'):
            diff,title=peer_action(db,c,u,t,op,x,a)
        elif op in ('shop','equip'):
            item=a.get('item')
            need(isinstance(item,str) and item in ITEMS,'Предмет недоступен')
            owned,equip=map(json.loads,db.execute('SELECT owned,equip FROM b11_user WHERE c=? AND u=?',(c,u)).fetchone())
            it=ITEMS[item];cat=it['group']
            if op=='shop':
                need(item not in owned,'Уже в коллекции')
                need(not overdue(db,c,u,t),OVERDUE_BLOCK)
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
        charge INTEGER CHECK(charge>=0),active INTEGER);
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
    if economy.started(db,c):return 0
    # The scheduled charge also applies to the first read after a restart,
    # even if the maintenance job hasn't run yet.
    charges=db.execute("""SELECT bill,charge FROM vault_loan WHERE c=? AND u=? AND bill<=?
        UNION ALL SELECT bill,CASE WHEN status='live' THEN owed ELSE charge END
        FROM peer12 WHERE c=? AND borrower=? AND bill<=? ORDER BY bill""",(c,u,w,c,u,w))
    debt=0
    prev=w
    for bill,amount in charges:
        debt=max(0,debt-SEED*max(0,(bill-prev)//WEEK))+amount
        prev=bill
    return max(0,SEED-max(0,debt-SEED*((w-prev)//WEEK)))

def collect(db,t):
    fines=[]  # late fines are charged after every debt due has been paid
    db.execute("UPDATE peer12 SET status='expired' WHERE status='offer' AND expires<=?",(t,))
    for i,c,l,r,z,bill in db.execute("SELECT id,c,lender,borrower,owed,bill FROM peer12 WHERE status='live' AND bill<=?",(t,)).fetchall():
        if economy.started(db,c):continue   # Club 37: collect_user below
        # Due date: the borrower's wallet pays first, the rest is held back from next week's football freebet.
        paid=min(z,first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,r))
        if db.execute("UPDATE peer12 SET status='settled',charge=? WHERE id=? AND status='live'",(z-paid,i)).rowcount:
            if paid:log(db,c,r,bill,'peerpay',paid,-paid,'Заём №'+str(i)+' · списано из кошелька',w=bill)
            pay_lender(db,c,l,i,z,z,bill)
            if z-paid:log(db,c,r,bill,'peer_offset',z-paid,0,'Заём №'+str(i)+' · удержано из фрибета '+str(z-paid)+' ₽',w=bill)
            fines.append((c,r,bill,z,'Пени за просрочку займа №'+str(i)))

    for i,c,u,bill,n,p in db.execute('SELECT id,c,u,bill,charge,principal FROM vault_loan WHERE active=1 AND bill<=?',(t,)).fetchall():
        if economy.started(db,c):continue
        paid=min(n,first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u))
        if db.execute('UPDATE vault_loan SET active=0,charge=? WHERE id=? AND active=1',(n-paid,i)).rowcount:
            if paid:log(db,c,u,bill,'repay',paid,-paid,'Кредит и проценты · списано из кошелька',w=bill)
            # The wallet pays the interest first; what is held from the freebet is not real money and stays out of the fund.
            to_fund(db,c,u,bill,'interest',min(paid,n-p),'Проценты по кредиту')
            fines.append((c,u,bill,n,'Пени за просрочку кредита'))
            if n-paid:log(db,c,u,bill,'offset',n-paid,0,'Кредит · удержано из фрибета '+day(bill)+' · '+str(n-paid)+' ₽',w=bill)
    for f in fines:penalty(db,*f)
    for c,u in db.execute("""SELECT p.c,p.borrower FROM peer12 p JOIN economy37 e ON e.c=p.c WHERE p.status='live' AND p.bill<=?
        UNION SELECT l.c,l.u FROM vault_loan l JOIN economy37 e ON e.c=l.c WHERE l.active=1 AND l.bill<=?
        UNION SELECT c,u FROM overdue39 WHERE done=0 ORDER BY 1,2""",(t,t)).fetchall():
        collect_user(db,c,u,t)

ORDER={'peer':0,'bank':1,'tax':2}
def debt_title(kind,ref):
    return {'peer':'заём №'+str(ref),'bank':'кредит №'+str(ref)}.get(kind) or 'налог · неделя с '+day(ref)

def debt_left(db,kind,ref,rest):
    """What is still owed on the debt itself, without fines."""
    if kind=='bank':return first(db,'SELECT charge FROM vault_loan WHERE id=? AND active=1',ref)
    if kind=='peer':return first(db,"SELECT owed FROM peer12 WHERE id=? AND status='live'",ref)
    return rest

def open_overdue(db,c,u,kind,ref,due,owed,t):
    """Start the overdue record of a loan once, with the one-time PENALTY fine. A loan the earlier rule already fined is not fined again."""
    fined=first(db,'SELECT 1 FROM collections37 WHERE c=? AND kind=? AND id=?',c,kind,ref)
    fine=0 if fined else owed*PENALTY//100
    if db.execute('INSERT OR IGNORE INTO overdue39(c,u,kind,ref,due,base,fine) VALUES(?,?,?,?,?,?,?)',(c,u,kind,ref,due,owed,fine)).rowcount and fine:
        log(db,c,u,t,'latefee',fine,0,'Штраф '+str(PENALTY)+' % за просрочку · '+debt_title(kind,ref)+' · '+str(fine)+' ₽')

def collect_user(db,c,u,t):
    """Overdue debts of one player, idempotent: open records for loans past their date, add the late fees for the
    full days that passed, then take the debts (players first, then the bank, then tax) and the fines from the
    wallet and the deposit. Runs in the caller's transaction; call it right after crediting a player's income."""
    if economy.started(db,c):
        for i,owed,bill in db.execute("SELECT id,owed,bill FROM peer12 WHERE c=? AND borrower=? AND status='live' AND bill<=?",(c,u,t)).fetchall():
            open_overdue(db,c,u,'peer',i,bill,owed,t)
        for i,owed,bill in db.execute('SELECT id,charge,bill FROM vault_loan WHERE c=? AND u=? AND active=1 AND bill<=?',(c,u,t)).fetchall():
            open_overdue(db,c,u,'bank',i,bill,owed,t)
    rows=db.execute('SELECT kind,ref,due,base,rest,days,fine FROM overdue39 WHERE c=? AND u=? AND done=0',(c,u)).fetchall()
    rows.sort(key=lambda r:(ORDER.get(r[0],9),r[2],r[1]))
    # 1. Late fees first, on what was unpaid during those days, so paying on day five still costs five days.
    for kind,ref,due,base,rest,days,fine in rows:
        now=max(0,(t-due)//DAY)
        if now<=days:continue
        left=debt_left(db,kind,ref,rest)
        fee=max(0,min(left*LATE_BP*(now-days)//10000,base*LATE_CAP//100-fine))
        db.execute('UPDATE overdue39 SET days=?,fine=fine+? WHERE c=? AND u=? AND kind=? AND ref=? AND days=?',(now,fee,c,u,kind,ref,days))
        if fee:log(db,c,u,t,'latefee',fee,0,'Пени '+str(LATE_BP/100).rstrip('0').rstrip('.')+' % в день · '+debt_title(kind,ref)+' · '+str(now-days)+' дн.')
    # 2. The debts themselves.
    for kind,ref,due,base,rest,days,fine in rows:
        left=debt_left(db,kind,ref,rest)
        if not left:continue
        if kind=='peer':
            paid=take(db,c,u,t,'peerpay',left,'Просрочка · возврат, '+debt_title(kind,ref))
            if paid:
                pay_lender(db,c,first(db,'SELECT lender FROM peer12 WHERE id=?',ref),ref,left,paid,t)
                if paid==left:db.execute("UPDATE peer12 SET status='settled' WHERE id=?",(ref,))
        elif kind=='bank':
            paid=take(db,c,u,t,'repay',left,'Просрочка · '+debt_title(kind,ref))
            if paid:
                p=first(db,'SELECT principal FROM vault_loan WHERE id=?',ref)
                to_fund(db,c,u,t,'interest',min(paid,max(0,left-p)),'Проценты по кредиту')
                remain=left-paid;p=min(p,remain)
                db.execute('UPDATE vault_loan SET principal=?,carry=?,stamp=max(stamp,due),charge=?,active=? WHERE id=?',
                           (p,(remain-p)*10000*WEEK,remain,int(remain>0),ref))
        else:
            label='Долг по налогу · неделя с '+day(ref)
            paid=take(db,c,u,t,'tax',left,label)
            if paid:
                to_fund(db,c,u,t,'tax',paid,label)
                db.execute('UPDATE overdue39 SET rest=rest-? WHERE c=? AND u=? AND kind=? AND ref=?',(paid,c,u,kind,ref))
    # 3. The fines, to the club fund.
    for kind,ref,*_ in rows:
        fine,got=db.execute('SELECT fine,fine_paid FROM overdue39 WHERE c=? AND u=? AND kind=? AND ref=?',(c,u,kind,ref)).fetchone()
        label='Пени за просрочку · '+debt_title(kind,ref)
        n=take(db,c,u,t,'penalty',fine-got,label)
        if n:
            to_fund(db,c,u,t,'penalty',n,label)
            db.execute('UPDATE overdue39 SET fine_paid=fine_paid+? WHERE c=? AND u=? AND kind=? AND ref=?',(n,c,u,kind,ref))
        rest=first(db,'SELECT rest FROM overdue39 WHERE c=? AND u=? AND kind=? AND ref=?',c,u,kind,ref)
        if not debt_left(db,kind,ref,rest) and fine-got==n:
            db.execute('UPDATE overdue39 SET done=1 WHERE c=? AND u=? AND kind=? AND ref=?',(c,u,kind,ref))

def liabilities(db,c,u):
    """Unpaid wealth tax and unpaid late fines: debts that no loan contract shows."""
    try:return first(db,'SELECT coalesce(sum(rest+fine-fine_paid),0) FROM overdue39 WHERE c=? AND u=? AND done=0',c,u)
    except sqlite3.OperationalError:return 0

def overdue(db,c,u,t=None):
    """Rubles the player owes past due right now (credit, loans from players, tax, fines); 0 when nothing is late.
    Other modules call it to refuse spending while it is not zero: need(not bank.overdue(db,c,u),bank.OVERDUE_BLOCK)."""
    t=t or int(time.time())
    n=first(db,'SELECT coalesce(sum(charge),0) FROM vault_loan WHERE c=? AND u=? AND active=1 AND bill<=?',c,u,t)
    n+=first(db,"SELECT coalesce(sum(owed),0) FROM peer12 WHERE c=? AND borrower=? AND status='live' AND bill<=?",c,u,t)
    return n+liabilities(db,c,u)
OVERDUE_BLOCK='Сначала погаси просроченный долг'

def overdue_view(db,c,u,t):
    debts=[]
    for kind,ref,due,base,rest,days,fine,got in db.execute("""SELECT kind,ref,due,base,rest,days,fine,fine_paid FROM overdue39
        WHERE c=? AND u=? AND done=0 ORDER BY due,ref""",(c,u)).fetchall():
        debts.append(dict(kind=kind,id=ref,title=debt_title(kind,ref),due=due,left=debt_left(db,kind,ref,rest),fine=fine-got,days=days,
                          cap=base*LATE_CAP//100))
    return dict(total=overdue(db,c,u,t),debts=debts,rules=OVERDUE_RULES,penalty=PENALTY,dailyBP=LATE_BP,cap=LATE_CAP)

def penalty(db,c,u,t,debt,label):
    """A fine for a debt collected after its due date: from the wallet, as far as it goes, to the fund."""
    n=min(debt*PENALTY//100,first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u))
    if n>0:
        log(db,c,u,t,'penalty',n,-n,label+' · '+str(PENALTY)+' %',w=week(t))
        to_fund(db,c,u,t,'penalty',n,label)

def periodic(db,t):
    collect(db,t)
    start=midnight(day(t))
    for c,u in db.execute('SELECT c,u FROM vault_save WHERE amount>0 AND stamp<?',(start,)).fetchall():
        accrue(db,c,u,start)

def loan(db,c,u,t):
    row=db.execute('SELECT id,stamp,due,bill,bp,principal,carry,charge FROM vault_loan WHERE c=? AND u=? AND active=1',(c,u)).fetchone()
    if not row:return None
    i,stamp,due,bill,bp,p,r,z=row
    denominator=10000*WEEK if economy.started(db,c) else DEN
    units=r+p*bp*max(0,min(t,due)-stamp)
    return dict(id=i,due=due,bill=bill,bp=bp,principal=p,units=units,owed=p+(units+denominator//2)//denominator,charge=z)

def vault(db,c,u,t):
    date,bp=rate(db,t)
    fresh=bool(date and t-midnight(date)<15*DAY)
    existing=loan(db,c,u,t)
    cap=SEED*DEN//(DEN+((bp or 0)+150)*WEEK) if fresh and not existing else 0
    start=economy.started(db,c)
    unlock=start+2*WEEK if start else 0
    if start:cap=economy.credit_base(db,c,u)//2 if t>=unlock and not existing else 0
    return dict(unlock=unlock,weeklyBP=500 if start else None,weekBill=week(t+WEEK-1)+WEEK,asof=date,bp=bp,fresh=fresh,cap=cap,loan=existing,now=t,base=base(db,c,u,week(t)),
        savings=first(db,'SELECT amount FROM vault_save WHERE c=? AND u=?',c,u),
        income=first(db,"SELECT coalesce(sum(n),0) FROM b11_tx WHERE c=? AND u=? AND kind='yield'",c,u))

def change(db,c,u,t,op,x,a):
    v=vault(db,c,u,t)
    denominator=10000*WEEK if v['weeklyBP'] else DEN
    if op in ('save','borrow'):need(not overdue(db,c,u,t),OVERDUE_BLOCK)
    if op=='save' or (op=='borrow' and not v['weeklyBP']):
        need(v['fresh'],'Ожидаем обновления ставки ЦБ')
        need(a.get('bp')==v['bp'],'Ставка изменилась. Обнови условия')
    if op in ('save','redeem'):
        delta=-x if op=='save' else x
        need(v['savings']>=delta,'На вкладе недостаточно средств')
        db.execute("""INSERT INTO vault_save VALUES(?,?,?,?,0) ON CONFLICT(c,u)
                   DO UPDATE SET amount=excluded.amount,stamp=excluded.stamp""",(c,u,v['savings']-delta,t))
        return delta,('Пополнение вклада' if delta<0 else 'Со вклада в кошелёк')
    if op=='borrow':
        need(not v['loan'] and x<=v['cap'],'Уже есть кредит или сумма выше лимита')
        bp=v['weeklyBP'] or v['bp']+150
        due=t+WEEK
        bill=due if v['weeklyBP'] else week(due-1)+WEEK
        need(a.get('weekBill')==v['weekBill'],'Обнови график кредита')
        charge=x+(x*bp*WEEK+denominator//2)//denominator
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
        interest=x-p
        p=accrued=0
    else:
        paid=interest=min(accrued//denominator,x)
        accrued-=paid*denominator
        p-=x-paid
    to_fund(db,c,u,t,'interest',interest,'Проценты по кредиту')
    charge=p+(accrued+p*q['bp']*max(0,q['due']-t)+denominator//2)//denominator
    db.execute('UPDATE vault_loan SET principal=?,carry=?,stamp=?,charge=?,active=? WHERE id=?',
               (p,accrued,t,charge,int(charge>0),q['id']))
    return -x,'Кредит погашен' if not charge else 'Частичное погашение кредита'

def schema12(db):
    db.executescript("""
    DROP TRIGGER IF EXISTS b11_loss;
    CREATE TABLE IF NOT EXISTS migrated12(version INTEGER PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS rights12(c INTEGER,u TEXT,gain INTEGER DEFAULT 0,credit INTEGER DEFAULT 0,
        saved INTEGER DEFAULT 0,PRIMARY KEY(c,u),CHECK(min(gain,credit,saved)>=0));
    CREATE TABLE IF NOT EXISTS fund12(id INTEGER PRIMARY KEY,own INTEGER,gain INTEGER,credit INTEGER,
        contract TEXT,returned INTEGER DEFAULT 0,legacy INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS peer12(id INTEGER PRIMARY KEY,c INTEGER,lender TEXT,borrower TEXT,
        amount INTEGER,bp INTEGER,owed INTEGER,status TEXT,expires INTEGER,due INTEGER,bill INTEGER,
        gain INTEGER DEFAULT 0,charge INTEGER DEFAULT 0,CHECK(lender<>borrower AND owed BETWEEN 0 AND 100000));
    CREATE UNIQUE INDEX IF NOT EXISTS one12 ON peer12(c,borrower) WHERE status='live';
    CREATE UNIQUE INDEX IF NOT EXISTS offer12 ON peer12(c,lender,borrower) WHERE status='offer';
    CREATE INDEX IF NOT EXISTS peerbill12 ON peer12(c,borrower,bill);
    CREATE INDEX IF NOT EXISTS peerdue12 ON peer12(status,bill);
    """)
    db.execute('BEGIN IMMEDIATE')
    if db.execute('INSERT OR IGNORE INTO migrated12 VALUES(1)').rowcount:
        t=int(time.time())
        db.execute("INSERT INTO fund12(id,own,gain,credit,legacy) SELECT id,stake,0,0,1 FROM sp_slip WHERE w=-1")
        for c,u,safe,flow in db.execute('SELECT c,u,safe,flow FROM b11_user').fetchall():
            net=first(db,'SELECT coalesce(sum(coalesce(pay,0)-stake),0) FROM sp_slip WHERE c=? AND u=? AND w=-1',c,u)
            old=flow+net
            need(old>=0,'Проверь остаток старого счёта')
            gain=credit=saved=moved=bal=0
            for kind,d in db.execute('SELECT kind,delta FROM b11_tx WHERE c=? AND u=? ORDER BY id',(c,u)):
                bal+=d
                if kind=='earn':gain+=d
                if kind=='borrow':credit+=d
                if kind=='offset':credit=0
                if kind=='repay':credit=max(0,credit+d)
                if kind=='withdraw':
                    back=min(moved,d);moved-=back;gain+=back
                if kind=='redeem':
                    back=min(saved,d);saved-=back;gain+=back
                if d<0:
                    spent=min(-d,gain);gain-=spent
                    if kind=='deposit':moved+=spent
                    if kind=='save':saved+=spent
                    credit=min(credit,max(0,bal-gain))
            if old:log(db,c,u,t,'merge',old,old,'Перенос остатка в единый баланс')
            pending=db.execute('SELECT id,stake FROM sp_slip WHERE c=? AND u=? AND w=-1 AND pay IS NULL ORDER BY id',(c,u)).fetchall()
            pool=max(0,moved+net+sum(x for _,x in pending))
            gain=min(safe,gain)+min(old,pool)
            pool=max(0,pool-old)
            for sid,stake in pending:
                db.execute('UPDATE fund12 SET gain=? WHERE id=?',(min(stake,pool),sid))
                pool=max(0,pool-stake)
            credit=min(credit,contract(db,c,u)[1],safe+old-gain)
            db.execute('INSERT OR REPLACE INTO rights12 VALUES(?,?,?,?,?)',(c,u,gain,credit,saved))
        db.execute('UPDATE b11_user SET flow=0,locked=0')
        db.execute("INSERT OR IGNORE INTO sp_sent SELECT DISTINCT c,((t+270000)/604800)*604800-270000 FROM sp_slip b WHERE w=-1 AND t<? AND NOT EXISTS(SELECT 1 FROM sp_slip p WHERE p.c=b.c AND p.w=((b.t+270000)/604800)*604800-270000)",(week(t),))
        for i,t0 in db.execute('SELECT id,t FROM sp_slip WHERE w=-1').fetchall():
            db.execute('UPDATE sp_slip SET w=? WHERE id=?',(week(t0),i))

def schema13(db):
    """13.0: durak, poker and 21 chips move into the wallet once. Chips that could be sold went at the old
    8 ₽ rate, the rest (starting and gifted) at 1 ₽. Untouched starting stacks are not converted."""
    # Runs inside the transaction schema12 opened, so the move is all-or-nothing.
    if not db.execute('INSERT OR IGNORE INTO migrated12 VALUES(13)').rowcount:
        return
    try:rows=db.execute("SELECT chat,game,uid,name,balance,games FROM club_players WHERE game IN ('durak','poker','21') AND balance>0").fetchall()
    except Exception:rows=[]
    t=int(time.time())
    for c,g,u,n,bal,games in rows:
        if bal==10000 and not games:
            db.execute('UPDATE club_players SET balance=0 WHERE chat=? AND game=? AND uid=?',(c,g,u));continue
        sell=min(bal,first(db,'SELECT n FROM b11_assets WHERE c=? AND u=? AND g=?',c,u,g))
        rub=sell*8+bal-sell
        ensure(db,c,u,n or 'Игрок')
        log(db,c,u,t,'merge',rub,rub,'Перенос: '+UNITS[g]+' '+format(bal,',').replace(',',' ')+' → '+format(rub,',').replace(',',' ')+' ₽')
        db.execute('UPDATE club_players SET balance=0 WHERE chat=? AND game=? AND uid=?',(c,g,u))
    db.execute('DELETE FROM b11_assets')

def peer_live(db,c,u):
    return bool(first(db,"SELECT 1 FROM peer12 WHERE c=? AND borrower=? AND status='live'",c,u))

def contract(db,c,u):
    rows=db.execute("""SELECT 'b'||id,principal FROM vault_loan WHERE c=? AND u=? AND active=1
        UNION ALL SELECT 'p'||id,min(amount,owed) FROM peer12 WHERE c=? AND borrower=? AND status='live'""",(c,u,c,u)).fetchall()
    return ",".join(i for i,_ in rows),sum(x for _,x in rows)

def rights(db,c,u):
    return db.execute('SELECT gain,credit FROM rights12 WHERE c=? AND u=?',(c,u)).fetchone() or (0,0)

def provenance(db,c,u,kind,d):
    """Every ruble in the wallet is the same. One rule: borrowed money is not put on deposit or lent on."""
    if kind in ('save','lend'):need(not contract(db,c,u)[1] and not business(db,c,u)[1],'Пока есть кредит или заём, вклад и выдача займов недоступны')

def weekly(db,c,u,w):
    if economy.started(db,c):return 0
    n=first(db,"""SELECT coalesce(sum(coalesce(b.pay,0)-b.stake+coalesce(f.own-f.returned,0)),0)
        FROM sp_slip b LEFT JOIN fund12 f ON f.id=b.id WHERE b.c=? AND b.u=? AND b.w=? AND coalesce(f.legacy,0)=0""",c,u,w)
    return base(db,c,u,w)+n-total(db,c,u,w,'earn')

def sweep(db,c,u,t):
    """Move football profit into the wallet as soon as it exists.

    Every week of coupons keeps its own account. The current week and every
    earlier week that still has an open coupon are swept the same way, so a
    coupon placed on Sunday and settled on Monday pays its profit at once
    instead of waiting for the rest of its week. Open coupons keep their
    freebet part held back, exactly as within the current week."""
    if economy.started(db,c):return
    now=week(t)
    weeks=[now]+[w for (w,) in db.execute("""SELECT DISTINCT b.w FROM sp_slip b WHERE b.c=? AND b.u=? AND b.w<?
        AND b.w>=(SELECT coalesce(min(w),0) FROM b11_epoch)
        AND NOT EXISTS(SELECT 1 FROM b11_settled a WHERE a.c=b.c AND a.u=b.u AND a.w=b.w)""",(c,u,now))]
    for w in weeks:
        surplus=weekly(db,c,u,w)-base(db,c,u,w)
        if surplus>0:log(db,c,u,t,'earn',surplus,surplus,'Прибыль со ставок'+('' if w==now else ' · неделя '+day(w)),w=w)

def fund(db,c,u,w,t,sid):
    if economy.started(db,c):
        own=first(db,'SELECT stake FROM sp_slip WHERE id=? AND c=? AND u=?',sid,c,u)
        need(own>0,'Купон не найден')
    else:
        own=max(0,-weekly(db,c,u,w))
    if not own:return
    g,k=rights(db,c,u)
    log(db,c,u,t,'stake',own,-own,'Ставка из кошелька №'+str(sid))
    a,b=rights(db,c,u)
    db.execute('INSERT INTO fund12(id,own,gain,credit,contract) VALUES(?,?,?,?,?)',(sid,own,g-a,k-b,contract(db,c,u)[0]))

def refund(db,sid,pay,t):
    who=db.execute('SELECT c,u FROM sp_slip WHERE id=?',(sid,)).fetchone()
    settle_wallet(db,sid,pay,t)
    if who and not economy.started(db,who[0]):sweep(db,*who,t)   # the profit reaches the wallet with the settlement, not on the next visit

def settle_wallet(db,sid,pay,t):
    row=db.execute("""SELECT c,u,stake,own,gain,credit,contract,legacy FROM fund12 JOIN sp_slip USING(id)
        WHERE id=? AND returned=0""",(sid,)).fetchone()
    if not row or not pay:return
    c,u,s,own,g,k,key,legacy=row
    back=pay if legacy else min(own,pay)
    # The profit on the wallet part of the stake is the player's own money: it goes straight to the wallet.
    # Only the profit on the freebet part stays in the week's football account (swept right after).
    gain=0 if legacy else max(0,pay-s)*own//s
    r=back+gain
    db.execute('UPDATE fund12 SET returned=? WHERE id=?',(r,sid))
    log(db,c,u,t,'return',back,back,'Расчёт купона №'+str(sid))
    if gain:log(db,c,u,t,'return',gain,gain,'Прибыль купона №'+str(sid))
    if gain:
        # The commission is charged on the profit of the wallet part of the stake only; the freebet part is free.
        fee=gain*SPORT_FEE//100
        if fee:
            log(db,c,u,t,'sportfee',fee,-fee,'Комиссия '+str(SPORT_FEE)+' % с выигрыша · купон №'+str(sid))
            to_fund(db,c,u,t,'sportfee',fee,'Комиссия с выигрыша · купон №'+str(sid))
    live,p=contract(db,c,u)
    a=min(r,g)+(max(0,pay-s) if legacy else 0)
    b=min(r-a,k,max(0,p-rights(db,c,u)[1])) if key and set(live.split(",")).intersection(key.split(",")) else 0
    db.execute('UPDATE rights12 SET gain=gain+?,credit=credit+? WHERE c=? AND u=?',(a,b,c,u))

def peers(db,c,u,t):
    people=[dict(id=i,name=n,tag=card[-4:]) for i,n,card in db.execute('SELECT u,n,card FROM b11_user WHERE c=? AND u<>? ORDER BY n,u',(c,u))]
    deals=[dict(id=i,out=l==u,other=r if l==u else l,n=x,bp=bp,owed=z,status=status,expires=e,due=d,bill=b)
        for i,l,r,x,bp,z,status,e,d,b in db.execute("""SELECT id,lender,borrower,amount,bp,owed,status,expires,due,bill
        FROM peer12 WHERE c=? AND (borrower=? OR lender=?) AND status IN ('offer','live') ORDER BY id DESC""",(c,u,u))]
    return dict(people=people,deals=deals,blocked=peer_live(db,c,u),incoming=sum(not q['out'] and q['status']=='offer' for q in deals))

def pay_lender(db,c,l,i,z,x,t):
    g=first(db,'SELECT gain FROM peer12 WHERE id=?',i)
    back=max(0,g-(z-x))
    log(db,c,l,t,'received',x,x,'Возврат займа №'+str(i))
    db.execute('UPDATE rights12 SET gain=gain+? WHERE c=? AND u=?',(back,c,l))
    db.execute('UPDATE peer12 SET gain=gain-?,owed=owed-? WHERE id=?',(back,x,i))

def peer_action(db,c,u,t,op,x,a):
    if op=='offer':
        r=a.get('recipient');bp=a.get('bp')
        need(isinstance(r,str) and r!=u and first(db,'SELECT 1 FROM b11_user WHERE c=? AND u=?',c,r),'Выбери игрока группы')
        need(type(bp)==int and bp>=0 and bp<=10**9)
        z=x+(x*bp+5000)//10000
        need(z<=SEED,'К возврату максимум 100 000 ₽')
        need(not contract(db,c,u)[1],'Пока есть кредит или заём, давать в долг нельзя')
        need(not overdue(db,c,u,t),OVERDUE_BLOCK)
        need(x<=first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u),'Не хватает средств в кошельке')
        need(not first(db,"SELECT 1 FROM peer12 WHERE c=? AND lender=? AND borrower=? AND status='offer'",c,u,r),'Сначала отмени прошлое предложение')
        i=db.execute("INSERT INTO peer12(c,lender,borrower,amount,bp,owed,status,expires) VALUES(?,?,?,?,?,?,'offer',?)",(c,u,r,x,bp,z,t+DAY)).lastrowid
        return 0,'Предложение №'+str(i)+' · к возврату '+str(z)+' ₽'
    i=a.get('deal')
    need(type(i)==int and 0<i<2**62)
    row=db.execute('SELECT lender,borrower,amount,owed,status FROM peer12 WHERE c=? AND id=?',(c,i)).fetchone()
    need(row and u==(row[0] if op=='cancel' else row[1]),'Предложение недоступно')
    l,r,n,z,status=row
    if op=='peerpay':
        need(status=='live' and x<=z,'Проверь остаток долга')
        pay_lender(db,c,l,i,z,x,t)
        if x==z:db.execute("UPDATE peer12 SET status='paid' WHERE id=?",(i,))
        return -x,'Погашение займа №'+str(i)
    need(status=='offer' and n==x,'Предложение истекло или уже закрыто')
    if op in ('cancel','decline'):
        db.execute('UPDATE peer12 SET status=? WHERE id=?',(op,i))
        return 0,'Предложение закрыто №'+str(i)
    need(not peer_live(db,c,r),'Сначала погаси заём у игрока')
    need(not overdue(db,c,u,t),OVERDUE_BLOCK)
    need(not overdue(db,c,l,t),'У игрока просроченный долг, заём сейчас недоступен')
    due=t+WEEK;bill=week(due-1)+WEEK
    need(a.get('weekBill')==bill,'Обнови срок возврата')
    g=rights(db,c,l)[0]
    log(db,c,l,t,'lend',n,-n,'Выдан заём №'+str(i))
    db.execute("UPDATE peer12 SET status='live',due=?,bill=?,gain=? WHERE id=?",(due,bill,g-rights(db,c,l)[0],i))
    log(db,c,r,t,'peer_in',n,n,'Получен заём №'+str(i))
    fee=n*LOAN_FEE//100
    if fee:
        log(db,c,r,t,'loanfee',fee,-fee,'Сбор '+str(LOAN_FEE)+' % за заём №'+str(i))
        to_fund(db,c,r,t,'loanfee',fee,'Сбор за заём №'+str(i))
    return 0,'Вернуть '+str(z)+' ₽ до '+day(due)

