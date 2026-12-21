"""Admin panel: a Mini App page only bot admins can open (Telegram ids in ADMIN_IDS).

Sections: players (balances, history, give/take, undo), tables (state, reset with refund),
economy (money supply, weekly sources and sinks, casino, loans) and service (backup, database,
admin log, announcements, results in chat). Every change is written to admin_log.
"""
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import admin
import bank
import club
import sport

DAY = 86400
CATS = {'biz': 'Бизнес', 'games': 'Столы', 'casino': 'Казино', 'sport': 'Футбол', 'markets': 'Прогнозы',
        'bonus': 'Бонусы и награды', 'tax': 'Налог на богатство', 'invest': 'Биржа', 'admin': 'Начисления админов', 'bank': 'Вклады и кредиты', 'peers': 'Займы между игроками'}
PEERS = {'peer_in', 'peerpay', 'lend', 'received'}


class Denied(Exception):
    pass


def need(ok, text):
    if not ok:
        raise ValueError(text)


record = admin.record
schema = admin.log_schema


def category(kind, label):
    if kind == 'award' and (label or '').startswith('Админ'):
        return 'admin'
    if kind in ('table', 'game'):
        return 'games'
    if kind in ('stake', 'return', 'earn', 'sport', 'sportfee'):
        return 'sport'
    if kind.startswith('pm_'):
        return 'markets'
    if kind in ('invest', 'stocks'):
        return 'invest'
    if kind == 'biz':
        return 'biz'
    if kind == 'casino':
        return 'casino'
    if kind in ('award', 'merge', 'reserve', 'dividend'):
        return 'bonus'
    if kind == 'tax':
        return 'tax'
    if kind in PEERS:
        return 'peers'
    return 'bank'


def names(db, c):
    return dict(db.execute('SELECT u,n FROM b11_user WHERE c=?', (c,)))


# ---------- read side ----------

def players(db, c, now):
    w = bank.week(now)
    cap = {r['id']: r['value'] for r in bank.wealth(db, c)}
    seen = dict(db.execute('SELECT u,max(t) FROM b11_tx WHERE c=? GROUP BY u', (c,)))
    vault = dict(db.execute('SELECT u,amount FROM vault_save WHERE c=?', (c,)))
    late = {u for u, in db.execute('SELECT u FROM vault_loan WHERE c=? AND active=1 AND due<?', (c, now))}
    late |= {u for u, in db.execute("SELECT borrower FROM peer12 WHERE c=? AND status='live' AND due<?", (c, now))}
    out = []
    for u, n, safe in db.execute('SELECT u,n,safe FROM b11_user WHERE c=? ORDER BY safe DESC,u', (c,)).fetchall():
        capital = cap.get(u, safe)
        tier = max(0, sum(capital >= cut for cut, _ in bank.TIERS) - 1)
        out.append(dict(id=u, n=n, safe=safe, ingame=bank.ingame(db, c, u)['total'], vault=vault.get(u, 0),
                        modern=bool(bank.economy.started(db,c)), debt=bank.contract(db, c, u)[1], freebet=bank.weekly(db, c, u, w), capital=capital,
                        level=bank.TIERS[tier][1], seen=seen.get(u), late=u in late))
    return out


def player(db, c, u, before=0):
    row = db.execute('SELECT n,safe FROM b11_user WHERE c=? AND u=?', (c, u)).fetchone()
    need(row, 'Игрок не найден')
    def slip(i, t, s, k, legs):
        legs = json.loads(legs or '[]')
        odds = 1.0
        for x in legs:
            odds *= float(x.get('price') or 1)
        title = legs[0].get('title', '') if len(legs) == 1 else (f'Экспресс · {len(legs)} событий' if k == len(legs) else f'Система {k} из {len(legs)}')
        return dict(id=i, t=t, stake=s, title=title, odds=round(odds, 2) if k == len(legs) else None)
    slips = [slip(*r) for r in db.execute('SELECT id,t,stake,k,legs FROM sp_slip WHERE c=? AND u=? AND pay IS NULL ORDER BY id DESC LIMIT 20', (c, u))]
    try:
        bets = [dict(id=i, t=t, stake=s, odds=o, q=q or '') for i, t, s, o, q in db.execute(
            """SELECT b.id,b.t,b.stake,b.odds,coalesce(p.q_ru,p.q,g.q) FROM pm_bet b
               LEFT JOIN pm_poly p ON b.kind='poly' AND p.id=b.m LEFT JOIN pm_own g ON b.kind<>'poly' AND g.id=b.m
               WHERE b.c=? AND b.u=? AND b.pay IS NULL ORDER BY b.id DESC LIMIT 20""", (c, u))]
    except sqlite3.OperationalError:
        bets = [dict(id=i, t=t, stake=s, odds=o, q='') for i, t, s, o in db.execute(
            'SELECT id,t,stake,odds FROM pm_bet WHERE c=? AND u=? AND pay IS NULL ORDER BY id DESC LIMIT 20', (c, u))]
    loans = [dict(kind='bank', amount=p, due=d) for p, d in db.execute('SELECT principal,due FROM vault_loan WHERE c=? AND u=? AND active=1', (c, u))]
    who = names(db, c)
    loans += [dict(kind='took', amount=min(a, o), due=d, who=who.get(l, l)) for l, a, o, d in db.execute(
        "SELECT lender,amount,owed,due FROM peer12 WHERE c=? AND borrower=? AND status='live'", (c, u))]
    loans += [dict(kind='gave', amount=min(a, o), due=d, who=who.get(b, b)) for b, a, o, d in db.execute(
        "SELECT borrower,amount,owed,due FROM peer12 WHERE c=? AND lender=? AND status='live'", (c, u))]
    return dict(id=u, n=row[0], safe=row[1], history=bank.journal(db, c, u, before), slips=slips, bets=bets, loans=loans)


def tables(db, c, now):
    who = names(db, c)
    out = []
    room = db.execute('SELECT state FROM rooms WHERE chat=?', (c,)).fetchone()
    if room:
        s = json.loads(room[0])
        out.append(dict(k='uno', title='Уно', phase=s.get('phase', 'lobby'), players=[s.get('names', {}).get(q, q) for q in s.get('players', [])],
                        pot=0, idle=None, turn=None))
    for k, body in db.execute('SELECT game,body FROM club_tables WHERE chat=? ORDER BY game', (c,)):
        if k not in club.GAMES:
            continue
        s = json.loads(body)
        pot = 0
        if s.get('phase') == 'game' and k in club.MONEY:
            cost = s.get('stake', 0) * s.get('series10', 1)
            pot = sum(s.get('_fees11', {}).get(q, cost) for q in s.get('ps', []))
        clock = s.get('clock10') or {}
        touched = s.get('touched')
        out.append(dict(k=k, title=club.GAMES[k][0], phase=s.get('phase', 'lobby'),
                        players=[s.get('names', {}).get(q, who.get(q, q)) for q in s.get('ps', [])], pot=pot,
                        idle=int(now - touched) if touched else None,
                        turn=s.get('names', {}).get(clock.get('p'), who.get(clock.get('p'))) if s.get('phase') == 'game' else None))
    return out


def economy(db, c, now):
    w = bank.week(now)
    wallets = bank.first(db, 'SELECT coalesce(sum(safe),0) FROM b11_user WHERE c=?', c)
    vault = bank.first(db, 'SELECT coalesce(sum(amount),0) FROM vault_save WHERE c=?', c)
    loans = bank.first(db, 'SELECT coalesce(sum(principal),0) FROM vault_loan WHERE c=? AND active=1', c)
    peers = bank.first(db, "SELECT coalesce(sum(min(amount,owed)),0) FROM peer12 WHERE c=? AND status='live'", c)
    ingame = sum(bank.ingame(db, c, u)['total'] for u, in db.execute('SELECT u FROM b11_user WHERE c=?', (c,)).fetchall())
    flow = {}
    for kind, label, delta in db.execute('SELECT kind,label,delta FROM b11_tx WHERE c=? AND t>=? AND delta<>0', (c, w)):
        row = flow.setdefault(category(kind, label), [0, 0])
        row[0 if delta > 0 else 1] += delta
    flow = [dict(k=k, title=CATS[k], plus=v[0], minus=v[1], net=v[0] + v[1]) for k, v in sorted(flow.items(), key=lambda x: -abs(x[1][0] + x[1][1]))]
    casino = bank.first(db, "SELECT coalesce(sum(delta),0) FROM b11_tx WHERE c=? AND t>=? AND kind='casino'", c, w)
    rounds = bank.first(db, "SELECT count(*) FROM b11_tx WHERE c=? AND t>=? AND kind='casino' AND label LIKE '%итог%'", c, w)
    # Wallet total at the end of each of the last 30 days: today's total minus what moved after that day.
    today = bank.week(now) + ((now - bank.week(now)) // DAY + 1) * DAY  # end of today, Moscow midnight
    ends = [today - i * DAY for i in range(29, -1, -1)]
    moves = db.execute('SELECT t,delta FROM b11_tx WHERE c=? AND t>=?', (c, ends[0])).fetchall()
    chart = [dict(d=bank.day(end - 1), v=wallets - sum(z for t, z in moves if t >= end)) for end in ends]
    who = names(db, c)
    debts = [dict(who=who.get(u, u), kind='Кредит клуба', amount=p, due=d, late=d < now)
             for u, p, d in db.execute('SELECT u,principal,due FROM vault_loan WHERE c=? AND active=1 ORDER BY due', (c,))]
    debts += [dict(who=who.get(b, b), kind='Заём у ' + who.get(l, l), amount=min(a, o), due=d, late=d < now)
              for l, b, a, o, d in db.execute("SELECT lender,borrower,amount,owed,due FROM peer12 WHERE c=? AND status='live' ORDER BY due", (c,))]
    snapshots=[dict(day=d,players=p,total=v,firms=f,buyers=b) for d,p,v,f,b in db.execute(
        'SELECT d,players,capital,firms,buyers FROM stats37 WHERE c=? ORDER BY d DESC LIMIT 15',(c,))]
    return dict(snapshots=snapshots,wallets=wallets, vault=vault, loans=loans, peers=peers, ingame=ingame, total=wallets + vault + ingame,
                flow=flow, made=sum(x['net'] for x in flow), casino=-casino, rounds=rounds, chart=chart, debts=debts,
                fund=bank.fund_total(db, c), fund_week={k: n for k, n in db.execute(
                    'SELECT kind,coalesce(sum(n),0) FROM b11_fund WHERE c=? AND t>=? GROUP BY kind', (c, bank.week(now)))})


def log(db, c, limit=40):
    who = names(db, c)
    return [dict(id=i, t=t, actor=who.get(a, a), action=x, target=tn or who.get(tg or '', ''), amount=n, detail=d,
                 undo=bool(tx) and not done and x in ('give', 'take'), undone=bool(done))
            for i, t, a, x, tg, tn, n, d, tx, done in db.execute(
                'SELECT id,t,actor,action,target,target_n,amount,detail,tx,undone FROM admin_log WHERE c=? ORDER BY id DESC LIMIT ?', (c, limit))]


def service(db, c, files):
    off = set(club.muted(db, c))
    return dict(notify=[dict(k=k, title=t, on=k not in off) for k, t in admin.GAMES.items()], log=log(db, c), **files())


LEG_WAIT = 7200   # a leg can be decided by hand two hours after kick-off
VERDICT = {1: 'прошёл', -1: 'не прошёл', 0: 'возврат'}


def ready(x,now):
    kickoff=x.get('t')
    if 'r' in x or type(kickoff)!=int or kickoff<=0 or now<kickoff+LEG_WAIT:
        return False
    event=sport.feed.events.get(x.get('id'))
    return not event or (sport.same_fixture(x,event) and event.get('s') not in ('Live','NotStarted','Postponed','Cancelled','Canceled','Abandoned'))


def coupons(db, c, now):
    """Open football coupons of the group, newest first, with the legs that still wait for a result."""
    out = []
    for i, u, t, s, k, raw in db.execute('SELECT id,u,t,stake,k,legs FROM sp_slip WHERE c=? AND pay IS NULL ORDER BY id DESC LIMIT 60', (c,)):
        legs = json.loads(raw or '[]')
        name = bank.first(db, 'SELECT n FROM b11_user WHERE c=? AND u=?', c, u) or 'Игрок'
        odds = 1.0
        for x in legs:
            odds *= float(x.get('price') or 1)
        out.append(dict(id=i, u=u, n=name, t=t, stake=s, k=k, odds=round(odds, 2) if k == len(legs) else None,
                        legs=[dict(i=j, title=x.get('title', ''), label=x.get('label', ''), league=x.get('league', ''),
                                   price=x.get('price'), t=x.get('t'), r=x.get('r'),
                                   event=x.get('id'),mid=x.get('mid'),gid=x.get('gid'),ready=ready(x,now)) for j, x in enumerate(legs)]))
    return out


def same_leg(a, b):
    return all(a.get(key)==b.get(key) for key in ('id','mid','t','title','league','label','gid'))


def leg(db, c, actor, b):
    """An admin decides a leg the feed cannot: the same pick in every open coupon of the group gets the result."""
    r = b.get('r')
    need(r in VERDICT and not isinstance(r, bool), 'Выберите итог')
    reason = str(b.get('reason') or '').strip()[:80]
    need(len(reason) >= 3, 'Напишите причину, например счёт матча')
    row = db.execute('SELECT legs FROM sp_slip WHERE id=? AND c=? AND pay IS NULL', (b.get('sid'), c)).fetchone()
    need(row, 'Купон уже рассчитан')
    legs = json.loads(row[0])
    i = b.get('i')
    need(isinstance(i, int) and 0 <= i < len(legs), 'Событие не найдено')
    pick = legs[i]
    need('r' not in pick, 'У этого события уже есть итог')
    now = int(time.time())
    need(now >= (pick.get('t') or 0) + LEG_WAIT, 'Итог можно поставить через 2 часа после начала матча')
    need(ready(pick,now),'Событие перенесено, ещё идёт или данные матча изменились')
    hits = []
    for sid, u, w, k, s, raw in db.execute('SELECT id,u,w,k,stake,legs FROM sp_slip WHERE c=? AND pay IS NULL', (c,)).fetchall():
        ls = json.loads(raw)
        if any('r' not in x and same_leg(x, pick) for x in ls):
            hits.append((sid, u, w, k, s, ls, raw))
    owners = {h[1] for h in hits}
    need(actor not in owners or len(admin.admins()) < 2, 'В этом событии есть ваш купон: итог ставит другой админ')
    who = bank.first(db, 'SELECT n FROM b11_user WHERE c=? AND u=?', c, actor) or 'Админ'
    paid = []
    for sid, u, w, k, s, ls, raw in hits:
        for x in ls:
            if 'r' not in x and same_leg(x, pick):
                x.update(r=r, resolution='admin', admin=who, reason=reason)
        pay = sport.store(db, sid, c, u, w, k, s, ls, raw, now)
        if pay is not None:
            paid.append(sid)
    ids = ', '.join('№' + str(h[0]) for h in hits)
    text = f"{pick.get('title', '')} · {pick.get('label', '')} → {VERDICT[r]}"
    sport.notify(db, c, f'⚖️ Итог вручную · {who}\n{text}\nПричина: {reason}\nКупоны {ids}')
    record(db, c, actor, 'leg', f'{text} · {reason} · купоны {ids}')
    done = f' · рассчитано {len(paid)}' if paid else ''
    return f'{VERDICT[r].capitalize()} · купонов {len(hits)}{done}'


def overview(db, c, u, now, files):
    return dict(me=u, admins=len(admin.admins()), players=players(db, c, now), tables=tables(db, c, now), coupons=coupons(db, c, now),
                economy=economy(db, c, now), service=service(db, c, files))


# ---------- write side ----------

def money(db, c, actor, b):
    u = str(b.get('u', ''))
    n = b.get('amount')
    need(isinstance(n, int) and not isinstance(n, bool) and 0 < abs(n) <= 10**9, 'Укажите сумму')
    reason = str(b.get('reason') or '').strip()[:60] or ('Начисление' if n > 0 else 'Списание')
    nonce = str(b.get('nonce') or '')[:40]
    need(nonce, 'Обновите страницу')
    name = bank.first(db, 'SELECT n FROM b11_user WHERE c=? AND u=?', c, u)
    need(name, 'Игрок не найден')
    safe = bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u)
    need(n > 0 or safe + n >= 0, f'В кошельке только {admin.money(safe)} ₽')
    try:
        bank.log(db, c, u, int(time.time()), 'award', n, n, 'Админ · ' + reason, 'panel:' + nonce)
    except sqlite3.IntegrityError:
        raise ValueError('Это действие уже выполнено')
    if n < 0:
        admin.to_fund(db, c, u, int(time.time()), -n, 'Списание админом · ' + reason)
    tx = db.execute('SELECT max(id) FROM b11_tx WHERE c=? AND u=?', (c, u)).fetchone()[0]
    record(db, c, actor, 'give' if n > 0 else 'take', reason, u, name, n, tx)
    return f'{name} · {n:+,} ₽'.replace(',', ' ')


def undo(db, c, actor, b):
    row = db.execute("SELECT target,target_n,amount,detail,tx,undone FROM admin_log WHERE id=? AND c=? AND action IN ('give','take')",
                     (b.get('id'), c)).fetchone()
    need(row, 'Операция не найдена')
    u, name, n, detail, tx, done = row
    need(tx is not None,'Операция из прошлой экономики')
    need(not done, 'Уже отменено')
    safe = bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', c, u)
    need(n < 0 or safe >= n, f'Не отменить: в кошельке у {name} уже только {admin.money(safe)} ₽')
    bank.log(db, c, u, int(time.time()), 'award', -n, -n, 'Админ · отмена: ' + detail, f'undo:{b.get("id")}')
    if n < 0:
        # The take put the money in the fund: the undo takes it back out.
        admin.to_fund(db, c, u, int(time.time()), n, 'Отмена списания · ' + detail)
    db.execute('UPDATE admin_log SET undone=1 WHERE id=?', (b.get('id'),))
    record(db, c, actor, 'undo', detail, u, name, -n)
    return f'Отменено · {name} · {-n:+,} ₽'.replace(',', ' ')


def act(db, c, actor, b):
    op = b.get('op')
    if op == 'money':
        return money(db, c, actor, b)
    if op == 'undo':
        return undo(db, c, actor, b)
    if op == 'leg':
        return leg(db, c, actor, b)
    if op == 'reset':
        k = str(b.get('game', ''))
        text = admin.handle(db, c, actor, 'reset', [k], None)
        record(db, c, actor, 'reset', text)
        return text
    if op == 'notify':
        k = str(b.get('game', ''))
        text = admin.handle(db, c, actor, 'notify', [k, 'on' if b.get('on') else 'off'], None)
        record(db, c, actor, 'notify', text)
        return text
    if op == 'announce':
        text = str(b.get('text') or '').strip()
        need(2 <= len(text) <= 1500, 'Текст объявления от 2 до 1500 символов')
        key = bank.first(db, 'SELECT key FROM rooms WHERE chat=?', c)
        db.execute('INSERT INTO club_messages(chat,game,room,text) VALUES(?,?,?,?)', (c, 'home', key, 'P28  /  Объявление\n' + text))
        record(db, c, actor, 'announce', text[:120])
        return 'Объявление уйдёт в чат в течение минуты'
    raise ValueError('Неизвестное действие')


def files_info(db_path):
    """Database size and the latest automatic backup, for the service screen."""
    def info():
        out = dict(size=None, backup=None, version='13')
        if db_path == ':memory:':
            return out
        base = Path(db_path).resolve()
        try:
            out['size'] = base.stat().st_size + sum(p.stat().st_size for p in base.parent.glob(base.name + '-wal'))
        except OSError:
            pass
        copies = sorted((p for p in (base.parent / 'p28-backups').glob('*.sqlite') if p.is_file()), key=lambda p: p.stat().st_mtime)
        if copies:
            out['backup'] = int(copies[-1].stat().st_mtime)
        return out
    return info


def handle(connect, identity, b, files, backup=None, wake=None):
    """One request. identity = (key, uid, name, photo) from the signed initData."""
    key, u, _, _ = identity
    if u not in admin.admins():
        raise Denied('Админка только для админов бота')
    op = b.get('op', 'view')
    now = int(time.time())
    with closing(connect()) as db:
        row = db.execute('SELECT chat FROM rooms WHERE key=?', (key,)).fetchone()
        need(row, 'Откройте админку из группы: /admin panel')
        c = row[0]
        out = {}
        if op == 'backup':
            need(backup, 'Копия базы недоступна')
            with db:
                record(db, c, u, 'backup', 'Копия базы в личку')
            backup(u)
            out['done'] = 'Готовлю копию базы, пришлю файлом в личку'
        elif op == 'player':
            return dict(player=player(db, c, str(b.get('u', '')), int(b.get('before') or 0)))
        elif op != 'view':
            with db:
                db.execute('BEGIN IMMEDIATE')
                out['done'] = act(db, c, u, b)
            print('Panel', u, c, op, flush=True)
            if op == 'reset' and wake:
                wake(c, str(b.get('game', '')))
            if op == 'money' or op == 'undo':
                out['player'] = player(db, c, str(b.get('u', '')) if op == 'money' else
                                       bank.first(db, 'SELECT target FROM admin_log WHERE id=?', b.get('id')))
        out.update(overview(db, c, u, now, files))
        return out


def install(app, connect, auth, db_path, backup=None, wake=None):
    import asyncio
    from aiohttp import web
    files = files_info(db_path)

    async def api(request):
        try:
            b = await request.json()
            need(isinstance(b, dict) and isinstance(b.get('auth'), str), 'Откройте админку через /admin panel')
            identity = auth(b['auth'])
            out = await asyncio.to_thread(handle, connect, identity, b, files, backup, wake)
            r = web.json_response(out, headers={'Cache-Control': 'no-store'}, dumps=lambda v: json.dumps(v, ensure_ascii=False))
            r.enable_compression()
            return r
        except Denied as e:
            return web.json_response({'error': str(e), 'denied': True}, status=403)
        except ValueError as e:
            return web.json_response({'error': str(e)}, status=400)
        except Exception as e:
            print('Panel', type(e).__name__, e, flush=True)
            return web.json_response({'error': 'Не получилось. Откройте админку заново'}, status=400)

    app.router.add_post('/admin-api', api)
