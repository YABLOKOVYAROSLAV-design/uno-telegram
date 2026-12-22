"""Club wallet rules. Each group switches once, inside the caller's write transaction."""
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import bank

START = 200_000
MONDAY = 30_000
VISIT = 2_000
STREAK = 6_000
WINS = {'uno': 3000, 'nard': 4000, 'mafia': 4000, 'city': 5000}
TAX = [(300_000, 1), (1_000_000, 2), (5_000_000, 3)]
SOURCES = ('rake', 'tax', 'interest', 'loanfee', 'sportfee', 'invest')


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS economy37(c INTEGER PRIMARY KEY,started INTEGER NOT NULL,
        last_week INTEGER NOT NULL,reviewed INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS members37(c INTEGER,u TEXT,t INTEGER,PRIMARY KEY(c,u));
    CREATE TABLE IF NOT EXISTS visits37(c INTEGER,u TEXT,last_day TEXT,run INTEGER,PRIMARY KEY(c,u));
    CREATE TABLE IF NOT EXISTS dividends37(c INTEGER,w INTEGER,pool INTEGER,paid INTEGER,PRIMARY KEY(c,w));
    CREATE TABLE IF NOT EXISTS stats37(c INTEGER,d INTEGER,t INTEGER,players INTEGER,wallets INTEGER,
        capital INTEGER,firms INTEGER,buyers INTEGER,PRIMARY KEY(c,d));
    CREATE TABLE IF NOT EXISTS seasons37(c INTEGER,season INTEGER,u TEXT,place INTEGER,capital INTEGER,
        PRIMARY KEY(c,season,place));
    CREATE TABLE IF NOT EXISTS collections37(c INTEGER,kind TEXT,id INTEGER,PRIMARY KEY(c,kind,id));
    """)
    # Keep every loan and all original IDs on upgrade. SQLite cannot drop a column CHECK in place.
    ddl = bank.first(db, "SELECT sql FROM sqlite_master WHERE name='vault_loan'")
    if ddl and 'BETWEEN 0 AND 100000' in ddl:
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('ALTER TABLE vault_loan RENAME TO previous_loan37')
            db.execute(ddl.replace('BETWEEN 0 AND 100000', '>=0'))
            db.execute('INSERT INTO vault_loan SELECT * FROM previous_loan37')
            db.execute('DROP TABLE previous_loan37')
            db.execute('CREATE UNIQUE INDEX vault_live ON vault_loan(c,u) WHERE active=1')
            db.execute('CREATE INDEX vault_bill ON vault_loan(c,u,bill)')


def started(db, c):
    return bank.first(db, 'SELECT started FROM economy37 WHERE c=?', c)


def join(db,c,u,t):
    db.execute('INSERT OR IGNORE INTO members37 VALUES(?,?,?)',(c,u,t))
    bank.award(db,c,u,'start37',t,START,'Стартовый капитал')


def enter(db,c,u,n,t):
    if not bank.first(db,'SELECT 1 FROM visits37 WHERE c=? AND u=? AND last_day=?',c,u,bank.day(t)):
        bank.ensure(db,c,u,n)
        visit(db,c,u,t)


def visit(db,c,u,t):
    d = bank.day(t)
    old, run = db.execute('SELECT last_day,run FROM visits37 WHERE c=? AND u=?',(c,u)).fetchone() or ('',0)
    if old >= d:
        return
    run = run+1 if old==bank.day(t-bank.DAY) else 1
    db.execute('INSERT OR REPLACE INTO visits37 VALUES(?,?,?,?)',(c,u,d,run))
    bank.award(db,c,u,d+'daily',t,VISIT,'Бонус дня')
    if run % 7 == 0:
        bank.award(db,c,u,d+'streak',t,STREAK,'Семь дней подряд')


def summary(db,c,u,t):
    start=started(db,c)
    if not start:
        return None
    run=bank.first(db,'SELECT run FROM visits37 WHERE c=? AND u=? AND last_day>=?',c,u,bank.day(t-bank.DAY))
    w=bank.week(t)
    days=[r[0] for r in db.execute("SELECT reason FROM b11_award WHERE c=? AND u=? AND reason BETWEEN ? AND ? AND reason LIKE '%daily'",
                                  (c,u,bank.day(w),bank.day(w+bank.WEEK-1)+'daily'))]
    paid=bank.first(db,"SELECT coalesce(sum(delta),0) FROM b11_tx WHERE c=? AND u=? AND w=? AND kind='dividend'",c,u,w)
    titles=['Чемпион клуба','Серебро клуба','Бронза клуба']
    medal=bank.first(db,'SELECT place FROM seasons37 WHERE c=? AND u=? ORDER BY season DESC LIMIT 1',c,u)
    return dict(start=start,run=run,visits=len(days),monday=MONDAY,streak=STREAK,next=w+bank.WEEK,
                wins=WINS,dividend=paid,season=1+(t-start)//(8*bank.WEEK),title=titles[medal-1] if medal else '')


def maintenance(db,t):
    w=bank.week(t)
    for c,start,last in db.execute('SELECT c,started,last_week FROM economy37 WHERE last_week<?',(w,)).fetchall():
        while last<w:
            due=last+bank.WEEK
            if not db.execute('UPDATE economy37 SET last_week=? WHERE c=? AND last_week=?',(due,c,last)).rowcount:
                break
            users=[u for u, in db.execute("""SELECT u FROM members37 WHERE c=? AND t<?""",(c,due))]
            gross=bank.first(db,"""SELECT coalesce(sum(n),0) FROM b11_fund WHERE c=? AND t>=? AND t<?
                              AND kind IN (?,?,?,?,?,?)""",c,last,due,*SOURCES)
            each=gross//(2*len(users)) if users else 0
            db.execute('INSERT INTO dividends37 VALUES(?,?,?,?)',(c,last,gross,each*len(users)))
            if each:
                db.execute("INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?, '',?,'distribution',?,'Дивиденды клуба')",
                           (c,due,-each*len(users)))
            for u in users:
                bank.award(db,c,u,'club'+str(due),due,MONDAY,'Клубная выплата')
                if each:
                    bank.log(db,c,u,due,'dividend',each,each,'Дивиденды клуба','dividend:'+str(last))
            last=due
    for c,start in db.execute('SELECT c,started FROM economy37').fetchall():
        elapsed=(t-start)//bank.DAY
        if elapsed>=1 and not bank.first(db,'SELECT 1 FROM stats37 WHERE c=? AND d=?',c,elapsed):
            snapshot(db,c,t,elapsed)
        season=elapsed//56
        if season and not bank.first(db,'SELECT 1 FROM seasons37 WHERE c=? AND season=?',c,season):
            for rank,row in enumerate(bank.wealth(db,c)[:3],1):
                db.execute('INSERT INTO seasons37 VALUES(?,?,?,?,?)',(c,season,row['id'],rank,row['value']))


def snapshot(db,c,t,d):
    total=sum(x['value'] for x in bank.wealth(db,c))
    wallets,players=db.execute('SELECT coalesce(sum(safe),0),count(*) FROM b11_user WHERE c=?',(c,)).fetchone()
    firms,buyers=db.execute("""SELECT count(distinct b.id),count(distinct s.u) FROM biz b JOIN biz_ownership s ON s.biz=b.id
                            WHERE b.c=? AND b.status='live'""",(c,)).fetchone()
    db.execute('INSERT OR IGNORE INTO stats37 VALUES(?,?,?,?,?,?,?,?)',(c,d,t,players,wallets,total,firms,buyers))
    return players,wallets,total,firms,buyers


def credit_base(db,c,u):
    # Only purchased shares. Escrow, holding reserves and a pawnshop's customer receivables are excluded.
    return bank.first(db,"""SELECT coalesce(sum(b.invested*s.bp/s.scale),0) FROM biz b JOIN biz_ownership s ON b.id=s.biz
        WHERE b.c=? AND s.u=? AND b.status='live'""",c,u)


def collect_debt(db,c,u,t,kind,i,owed,principal=0,lender=None):
    """Keep the unpaid portion active. Never pay a lender with newly created rubles."""
    paid=min(owed,bank.first(db,'SELECT safe FROM b11_user WHERE c=? AND u=?',c,u))
    if paid:
        bank.log(db,c,u,t,'peerpay' if lender else 'repay',paid,-paid,'Автопогашение · №'+str(i))
        if lender:
            bank.pay_lender(db,c,lender,i,owed,paid,t)
            if paid==owed:
                db.execute("UPDATE peer12 SET status='settled' WHERE id=?",(i,))
        else:
            interest=min(paid,owed-principal)
            bank.to_fund(db,c,u,t,'interest',interest,'Проценты по кредиту')
            remain=owed-paid
            db.execute("""UPDATE vault_loan SET principal=?,carry=?,stamp=due,charge=?,active=? WHERE id=?""",
                       (min(principal,remain),max(0,remain-principal)*10000*bank.WEEK,remain,int(remain>0),i))
    if db.execute('INSERT OR IGNORE INTO collections37 VALUES(?,?,?)',(c,kind,i)).rowcount:
        bank.penalty(db,c,u,t,owed,'Пени за просрочку · №'+str(i))


def backup_locked(connect,folder,tag):
    """The caller holds BEGIN IMMEDIATE. Use an independent reader so SQLite backup cannot deadlock."""
    import tempfile
    folder=Path(folder)
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=tag+'-',suffix='.tmp',dir=folder)
    os.close(fd)
    path=Path(tmp).with_suffix('.sqlite')
    try:
        with closing(connect()) as source,closing(sqlite3.connect(tmp)) as copy:
            source.backup(copy,pages=256)
            if copy.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:
                raise RuntimeError('SQLite integrity check failed')
            if not copy.execute('SELECT count(*) FROM b11_user').fetchone()[0]:
                raise RuntimeError('Missing wallet accounts')
        os.replace(tmp,path)
        print('Club37 | verified',path.name,path.stat().st_size,'bytes',flush=True)
        return path
    finally:
        Path(tmp).unlink(missing_ok=True)


def reset_group(db,c,t,announce):
    import club
    import json
    w=bank.week(t)
    bank.need(c<0 and bank.first(db,'SELECT 1 FROM rooms WHERE chat=?',c),'Группа не найдена')
    # Include real players who have only used UNO or the sports centre.
    for u,name in db.execute('''SELECT uid,name FROM scores WHERE chat=? UNION SELECT uid,name FROM club_players WHERE chat=?
                                 UNION SELECT u,n FROM sp_people WHERE c=?''',(c,c,c)).fetchall():
        if str(u).isdigit() and int(u)>0 and not bank.first(db,'SELECT 1 FROM b11_user WHERE c=? AND u=?',c,u):
            bank.ensure(db,c,str(u),name or 'Игрок')
    users=[u for u, in db.execute('SELECT u FROM b11_user WHERE c=?',(c,))]
    bank.need(not started(db,c),'Перезапуск уже выполнен')
    db.execute('INSERT INTO economy37(c,started,last_week) VALUES(?,?,?)',(c,t,w))
    # No legacy undo, delayed settlements, escrow or locked chips can pay into the new book.
    db.execute('UPDATE admin_log SET tx=NULL WHERE c=?',(c,))
    db.execute("""DELETE FROM club_messages WHERE chat=? AND (game='business'
                 OR (game='sport' AND text NOT LIKE '[P28:%')
                 OR (game='markets' AND text LIKE '%исход%'))""",(c,))
    for table,key,parent in [('fund12','id','sp_slip'),('sp_closed10','id','sp_slip'),('sp_part','parent','sp_slip'),
                             ('biz_seen','slip','sp_slip'),('biz_pledge','pool','biz_pool')]:
        db.execute(f'DELETE FROM {table} WHERE {key} IN (SELECT id FROM {parent} WHERE c=?)',(c,))
    db.execute('DELETE FROM biz_market22 WHERE offer IN (SELECT id FROM biz_offer WHERE biz IN (SELECT id FROM biz WHERE c=?))',(c,))
    db.execute('DELETE FROM city_contract WHERE buyer IN (SELECT id FROM biz WHERE c=?) OR seller IN (SELECT id FROM biz WHERE c=?)',(c,c))
    for table in 'biz_service biz_log biz_offer biz_share biz_fine city_day city_vote city_team city_branch city_plan'.split():
        db.execute(f'DELETE FROM {table} WHERE biz IN (SELECT id FROM biz WHERE c=?)',(c,))
    db.execute("CREATE TABLE IF NOT EXISTS past_games37 AS SELECT * FROM b11_games WHERE 0")
    db.execute("INSERT INTO past_games37 SELECT * FROM b11_games WHERE c=?",(c,))
    for table in ('''vault_save vault_loan peer12 rights12 b11_assets b11_fund b11_tx b11_award b11_settled
                     b11_mvp b11_taxweek b11_games sp_slip sp_sent pm_bet pawn_loan biz biz_posted biz_pool
                     city_group city_game city_bid stock_real inv_pos inv_order inv_tx inv_event inv_snap
                     bench22 club_snap22 inv_pool''').split():
        db.execute(f'DELETE FROM {table} WHERE c=?',(c,))
    db.execute('''UPDATE inv_acct SET rub=0,usd=0,rub_hold=0,usd_hold=0,tax_base=0,deposited=0,realized=0,
                  rev=rev+1,opened=? WHERE c=?''',(t,c))
    db.execute("""UPDATE arcade13 SET balance=0,rev=rev+1,body='{"round":null,"history":[]}' WHERE chat=?""",(c,))
    for table in ('jackpot','jackpot_day','jackpot_hit'):   # the pot restarts from the new fund
        db.execute(f'DELETE FROM {table} WHERE c=?',(c,))
    for k,raw in db.execute("SELECT game,body FROM club_tables WHERE chat=? AND game IN ('21','durak','poker')",(c,)).fetchall():
        game=json.loads(raw)
        if game.get('phase')=='game':
            fresh=club.table(k,game['rev']+1,game.get('button',0))
            db.execute('UPDATE club_tables SET body=? WHERE chat=? AND game=?',(json.dumps(fresh),c,k))
    db.execute('UPDATE club_players SET balance=0 WHERE chat=?',(c,))
    db.execute('UPDATE b11_user SET safe=0,flow=0,locked=0 WHERE c=?',(c,))
    db.execute('INSERT INTO b11_taxweek VALUES(?,?)',(c,w))
    for u in users:
        join(db,c,u,t)
    count,total,capital,firms,_=snapshot(db,c,t,0)
    if count!=len(users) or capital!=total or total!=START*count or firms:
        raise RuntimeError('Inconsistent opening balance')
    if announce:
        date=datetime.fromtimestamp(t,bank.MSK).strftime('%d.%m.%Y')
        msg=(f'P28 Club · старт {date}\n\nКаждый начинает с 200 000 игровых ₽. Старые деньги, долги, купоны и активы обнулены. '
             'Статистика партий и оформление сохранены.\n\nПо понедельникам +30 000 ₽. За заход +2 000 ₽ в день, за 7 дней подряд ещё +6 000 ₽. '
             'Победы приносят 3 000–5 000 ₽ раз в день на игру. Половину налогов, комиссий и процентов фонд делит поровну.\n\n'
             'Бизнес перечисляет доход ежедневно. Выкуп клубом 80%, совместная покупка втроём дешевле на 10%. '
             'Футбол только из кошелька, комиссия 2% с прибыли. Казино до 15 000 ₽.\n'
             'Налог с суммы выше 300 000 ₽ по ступеням 1/2/3%. Кредиты через 14 дней под 5% за неделю, до половины стоимости своих долей.')
        db.execute("INSERT INTO club_messages(chat,game,room,text) SELECT chat,'home',key,? FROM rooms WHERE chat=?",(msg,c))
    return count,total


def launch(connect,folder,groups,announce=False,now=None):
    """One authorized cutover. None selects all existing Telegram groups."""
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        all_rooms=groups is None
        if all_rooms:
            if bank.first(db,'SELECT 1 FROM migrated12 WHERE version=37'):
                return []
            groups=[c for c, in db.execute('SELECT chat FROM rooms WHERE chat<0')]
            bank.need(groups,'Нет доступных групп')
        pending=[c for c in set(groups) if not started(db,c)]
        if not pending:
            return []
        backup_locked(connect,folder,'before-club37')
        t=now or int(time.time())
        totals=[reset_group(db,c,t,announce) for c in pending]
        if all_rooms:
            db.execute('INSERT INTO migrated12 VALUES(37)')
            db.execute('''CREATE TRIGGER IF NOT EXISTS new_club37 AFTER INSERT ON rooms WHEN NEW.chat<0
                          BEGIN
                            INSERT OR IGNORE INTO economy37(c,started,last_week)
                            VALUES(NEW.chat,unixepoch(),((unixepoch()+270000)/604800)*604800-270000);
                            INSERT OR IGNORE INTO b11_taxweek VALUES(NEW.chat,((unixepoch()+270000)/604800)*604800-270000);
                          END''')
    print('Club37 | committed groups',len(totals),'players',sum(x for x,_ in totals),'wallets',sum(y for _,y in totals),
          'queued',len(totals) if announce else 0,'start',t,flush=True)
    return totals


def review(connect,folder,t):
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        due=db.execute('SELECT c,started FROM economy37 WHERE reviewed=0 AND started<=?',(t-14*bank.DAY,)).fetchall()
        if not due:return
        backup_locked(connect,folder,'review-club37')
        for c,start in due:
            data=snapshot(db,c,t,(t-start)//bank.DAY)
            prior=bank.first(db,'SELECT capital FROM stats37 WHERE c=? AND d=7',c)
            growth=round((data[2]/prior-1)*100,1) if prior else None
            print('Club37 | review players wallets capital firms buyers',data,'weekly growth %',growth,
                  'over 20%',None if growth is None else growth>20,flush=True)
            db.execute('UPDATE economy37 SET reviewed=? WHERE c=?',(t,c))
