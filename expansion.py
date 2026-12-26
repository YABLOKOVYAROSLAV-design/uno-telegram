"""Non-binding inter-holding proposals, inside business.act's transaction.

Both councils vote separately, even for overlapping memberships. No money,
rights or contracts are transferred. Executable orders require fresh consent.
"""
import json

import joint
from bank import need

ACTIONS = ('expandPlan', 'expandVote')
KINDS = {'tender':'Частный тендер', 'franchise':'Франшиза',
         'acquire':'Предложение о выкупе', 'mega':'Мегапроект'}


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS expansion_plan (
        id INTEGER PRIMARY KEY AUTOINCREMENT, c INTEGER, src INTEGER, dst INTEGER,
        deadline INTEGER, state TEXT, body TEXT, snapshot TEXT, votes TEXT)""")
    db.execute('CREATE INDEX IF NOT EXISTS expansion_chat ON expansion_plan(c,state,deadline)')


def snapshot(db,c,h):
    import business
    people=sorted(joint.members(db,c,h))
    if not people:
        return None
    firms={str(i):business.holders(db,i) for i in joint.firms(db,h)}
    return dict(people=people,firms=firms)


def current(db,c,src,dst):
    return {str(h):snapshot(db,c,h) for h in (src,dst) if h}


def action(db,c,u,q,t):
    h=q.get('h')
    joint.active(db,c,u,h)
    if q['op']=='expandPlan':
        dst,kind,title,n,days=(q.get(k) for k in ('target','kind','title','amount','days'))
        need(isinstance(kind,str) and kind in KINDS,'Выберите тип предложения')
        need(type(dst) is int and 0<=dst<2**53 and dst!=h and
             (dst or kind=='mega'),'Выберите другой холдинг')
        need(isinstance(title,str) and title.isprintable() and 3<=len(title.strip())<=90,
             'Опишите предмет предложения от 3 до 90 символов')
        need(type(n) is int and 1<=n<=100_000_000,'Укажите бюджет до 100 млн ₽')
        need(type(days) is int and 1<=days<=365,'Срок от 1 до 365 дней')
        snap=current(db,c,h,dst)
        need(all(snap.values()),'Холдинг недоступен')
        body=json.dumps(dict(kind=kind,title=title.strip(),amount=n,days=days))
        raw=json.dumps(snap,sort_keys=True)
        other=db.execute("""SELECT body,snapshot FROM expansion_plan WHERE c=? AND src=?
                         AND state IN ('internal','sent') AND deadline>?""",(c,h,t)).fetchall()
        need((body,raw) not in other,'Уже на согласовании')
        need(len(other)<20,'Дождитесь ответов по открытым предложениям')
        db.execute("""INSERT INTO expansion_plan(c,src,dst,deadline,state,body,snapshot,votes)
                    VALUES(?,?,?,?,'internal',?,?,?)""",
                   (c,h,dst,t+joint.DURATION,body,raw,json.dumps({str(h):[u]})))
        return 'Ваш голос принят. Ждём остальных участников холдинга'
    pid,yes=q.get('plan'),q.get('yes')
    need(q['op']=='expandVote' and type(pid) is int and 0<pid<2**53 and type(yes) is bool,
         'Проверьте решение')
    row=db.execute('SELECT src,dst,state,snapshot,votes FROM expansion_plan WHERE c=? AND id=? AND deadline>?',
                   (c,pid,t)).fetchone()
    need(row,'Предложение недоступно')
    src,dst,state,raw,v=row
    need((state=='internal' and h==src) or (state=='sent' and h==dst),'Сейчас голосует другой совет или решение закрыто')
    snap=json.loads(raw)
    need(current(db,c,src,dst)==snap,'Состав или доли изменились. Создайте новое предложение')
    votes=json.loads(v)
    side=votes.setdefault(str(h),[])
    if not yes:
        state='cancelled' if h==src else 'declined'
    else:
        need(u not in side,'Вы уже проголосовали')
        side.append(u)
        if sorted(side)==snap[str(h)]['people']:
            state='sent' if dst and h==src else 'agreed'
    db.execute('UPDATE expansion_plan SET state=?, votes=? WHERE c=? AND id=?',(state,json.dumps(votes),c,pid))
    return {'sent':'Предложение отправлено партнёрам','agreed':'Намерение согласовано без списаний',
            'cancelled':'Предложение снято','declined':'Предложение отклонено'}.get(state,'Голос принят')


def info(db,c,u,t):
    groups=[dict(id=h,name=n) for h,n in db.execute('SELECT id,name FROM joint38 WHERE c=? ORDER BY id',(c,))]
    own={i for i, in db.execute('SELECT m.h FROM joint_member38 m JOIN joint38 g ON g.id=m.h WHERE g.c=? AND m.u=?',(c,u))}
    plans=[]
    cache={}
    for pid,src,dst,end,state,body,raw,v in db.execute(
            'SELECT id,src,dst,deadline,state,body,snapshot,votes FROM expansion_plan WHERE c=? AND deadline>? ORDER BY id DESC',(c,t-7*86400)):
        if not own.intersection((src,dst)):
            continue
        snap=json.loads(raw)
        votes=json.loads(v)
        active=state in ('internal','sent')
        if active:
            for k in snap:
                if k not in cache:
                    cache[k]=snapshot(db,c,int(k))
            if any(cache[k]!=s for k,s in snap.items()):
                state='stale'
            elif end<=t:
                state='expired'
        for h in (src,dst):
            if h not in own or u not in snap[str(h)]['people']:
                continue
            if h==dst and not (str(dst) in votes or len(votes[str(src)])==len(snap[str(src)]['people']) and state!='cancelled'):
                continue
            side=src if state=='internal' else dst or src
            plans.append(dict(id=pid,h=h,src=src,dst=dst,deadline=end,state=state,
                              count=len(votes.get(str(side),[])),total=len(snap[str(side)]['people']),
                              canVote=state in ('internal','sent') and side==h,
                              voted=u in votes.get(str(h),[]),**json.loads(body)))
    return dict(kinds=KINDS,groups=groups,plans=plans)
