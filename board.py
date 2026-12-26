"""Holding reports and voluntary allocation of future cash-desk income."""
import bank
import city
import joint

ACTIONS = ('reinvestPolicy',)
ROLES = ('Координатор', 'Финансы', 'Развитие', 'Госзаказы', 'Поставки', 'Без должности')


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS board_policy(
      h INTEGER,u TEXT,rate INTEGER NOT NULL DEFAULT 0 CHECK(rate BETWEEN 0 AND 100),
      role TEXT NOT NULL DEFAULT '', PRIMARY KEY(h,u));
    CREATE TABLE IF NOT EXISTS board_cash(
      h INTEGER,u TEXT,biz INTEGER,t INTEGER,gross INTEGER,saved INTEGER);
    CREATE INDEX IF NOT EXISTS board_time ON board_cash(h,u,t);
    CREATE TRIGGER IF NOT EXISTS board_exit AFTER DELETE ON joint_member38
      BEGIN DELETE FROM board_policy WHERE h=OLD.h AND u=OLD.u; END;
    """)


def action(db,c,u,q,t):
    h,rate=q.get('h'),q.get('rate')
    joint.active(db,c,u,h)
    bank.need(type(rate) is int and rate in (0,20,40,70,100),'Выберите долю реинвестирования')
    db.execute("""INSERT INTO board_policy(h,u,rate) VALUES(?,?,?)
                ON CONFLICT(h,u) DO UPDATE SET rate=excluded.rate""",(h,u,rate))
    return f'В личный резерв пойдёт {rate}% ваших следующих выплат из касс'


def reinvest(db,b,u,n,t):
    h=joint.holding(db,b['id'])
    if not h:
        return
    rate=bank.first(db,'SELECT rate FROM board_policy WHERE h=? AND u=?',h,u) or 0
    saved=n*rate//100
    if saved:
        joint.action(db,b['c'],u,dict(op='jointIn',h=h,n=saved),t)
    db.execute('INSERT INTO board_cash VALUES(?,?,?,?,?,?)',(h,u,b['id'],t,n,saved))


def info(db,c,u,t):
    import business as biz
    start=bank.week(t)
    ranks=db.execute("""SELECT g.id,g.name,sum(CASE WHEN b.w=? THEN b.week_in-b.week_cost ELSE 0 END) AS net
        FROM joint38 g JOIN joint_firm38 f ON f.h=g.id JOIN biz b ON b.id=f.biz
        WHERE g.c=? AND b.status='live' GROUP BY g.id ORDER BY net DESC,g.id""",(start,c)).fetchall()
    groups=[]
    for rank,(h,name,net) in enumerate(ranks,1):
        members=joint.members(db,c,h)
        if u not in members:
            continue
        policies={x:(rate,role) for x,rate,role in db.execute('SELECT u,rate,role FROM board_policy WHERE h=?',(h,))}
        gross,saved=db.execute('SELECT coalesce(sum(gross),0),coalesce(sum(saved),0) FROM board_cash WHERE h=? AND u=? AND t>=?',(h,u,start)).fetchone()
        firms=[biz.row(db,i) for i in joint.firms(db,h)]
        flows=[]
        for a in firms:
            for b in firms:
                if b['kind'] not in city.SUPPLY.get(a['kind'],()):
                    continue
                supplier=city.supply(db,b['id'],bank.day(t+bank.DAY))
                flows.append(dict(seller=a['id'],buyer=b['id'],ask=city.plan(db,a['id'],a['kind'])['ask'],
                                  state='blocked' if city.shared(db,a['id'],b['id']) else 'active' if supplier and supplier[0]==a['id'] else 'busy' if supplier else 'free'))
        groups.append(dict(h=h,rank=rank,rate=policies.get(u,(0,''))[0],gross=gross,saved=saved,
            value=sum(biz.worth(db,b) for b in firms),flows=flows,
            roles=[dict(name=biz.name_of(db,c,x),me=x==u,role=policies.get(x,(0,''))[1]) for x in members]))
    return dict(groups=groups,roles=ROLES,count=len(ranks))
