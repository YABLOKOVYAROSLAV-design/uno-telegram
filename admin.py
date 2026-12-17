"""Admin commands for the bot owner: /admin in a group. Allowed Telegram ids come from ADMIN_IDS."""
import json
import sqlite3
import os
import re
import time
from contextlib import closing

import bank
import club
import markets
from game import lobby

GAMES = {'uno': 'Уно', **{k: v[0] for k, v in club.GAMES.items()}, 'sport': 'Футбол', 'markets': 'Прогнозы'}
ALIASES = {'nardy': 'nard', 'monopoly': 'city', 'футбол': 'sport', 'market': 'markets', 'прогнозы': 'markets'}

HELP = """Админ-команды. Ответьте на сообщение игрока, если команда про него.
/admin balance — счета игрока
/admin give 5000 [причина] — начислить игровые ₽ в сейф
/admin take 5000 [причина] — списать игровые ₽
/admin chips poker 1000 — добавить валюту игры (durak, poker, 21), минус списывает
/admin reset durak — сбросить зависший стол, взносы вернутся игрокам
/admin notify — итоги в чат по играм; /admin notify poker off — выключить, on — включить
/admin market <ссылка polymarket> [название] — добавить рынок Polymarket в прогнозы группы
/admin market off <номер> — убрать его
/admin backup — прислать копию базы вам в личку
/admin id — ваш Telegram id"""


def admins():
    return {x for x in re.split(r'[\s,;]+', os.environ.get('ADMIN_IDS', '')) if x.isdigit()}


def snapshot(connect, folder):
    """A checked, gzipped copy of the live database. Returns (path, size of the database in bytes)."""
    import gzip
    import shutil
    from pathlib import Path
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / 'admin-backup.sqlite'
    with closing(connect()) as source, closing(sqlite3.connect(raw)) as copy:
        source.backup(copy, pages=256)
        if copy.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('Копия не прошла проверку SQLite')
    out = folder / ('p28-' + time.strftime('%Y-%m-%d-%H%M') + '.sqlite.gz')
    with open(raw, 'rb') as src, gzip.open(out, 'wb', 6) as dst:
        shutil.copyfileobj(src, dst)
    size = raw.stat().st_size
    raw.unlink()
    return out, size


def backup_hour():
    """Hour (Moscow time) for the weekly backup DM from BACKUP_HOUR, default 5. None if turned off."""
    raw = os.environ.get('BACKUP_HOUR', '5').strip().lower()
    if raw in ('off', 'no', 'выкл', ''):
        return None
    return int(raw) if raw.isdigit() and int(raw) < 24 else 5


TRIES = 3  # attempts per admin per week, so a dead DM does not retry every few minutes


def week_of(now):
    """ISO week key like '2026-W51' for a datetime."""
    y, w, _ = now.isocalendar()
    return f'{y}-W{w:02d}'


def weekly_due(state, now, hour):
    """Admins who should get this week's backup: from Monday BACKUP_HOUR on, once per ISO week.
    state is {uid: {'week', 'ok', 'tries'}} from the last runs."""
    if hour is None or (now.weekday() == 0 and now.hour < hour):
        return []
    week = week_of(now)
    due = []
    for u in sorted(admins()):
        last = state.get(u) or {}
        if last.get('week') != week or (not last.get('ok') and last.get('tries', 0) < TRIES):
            due.append(u)
    return due


def weekly_mark(state, week, uid, ok):
    last = state.get(uid) or {}
    tries = last.get('tries', 0) + 1 if last.get('week') == week else 1
    state[uid] = {'week': week, 'ok': bool(ok), 'tries': tries}
    return state


def game_arg(raw, allowed):
    k = ALIASES.get(raw.lower(), raw.lower()) if raw else ''
    if k not in allowed:
        raise ValueError('Укажите игру: ' + ', '.join(allowed))
    return k


def amount_arg(raw, signed=False):
    if not re.fullmatch(r'[+-]?\d{1,9}' if signed else r'\+?\d{1,9}', raw or ''):
        raise ValueError('Укажите сумму числом')
    n = int(raw)
    if n == 0:
        raise ValueError('Сумма должна быть не ноль')
    return n


def money(n):
    return f'{n:,}'.replace(',', ' ')


def run(connect, chat, actor, text, target=None, wake=None, message_id=None):
    """Handle '/admin ...' text. target is (uid, name) of the replied-to user. Returns the reply.
    message_id makes money commands run once even if Telegram redelivers the update."""
    args = text.split()[1:]
    sub = args[0].lower() if args else 'help'
    if sub == 'id':
        return f'Ваш Telegram id: {actor}'
    if actor not in admins():
        return f'Команда только для админов бота. Ваш id: {actor}. Добавьте его в переменную ADMIN_IDS на сервере.'
    if sub == 'help':
        return HELP
    if sub == 'market':
        # Talks to Polymarket, so it runs outside the database transaction.
        if len(args) >= 3 and args[1].lower() in ('off', 'del', 'убрать'):
            return markets.unpin(connect, chat, args[2])
        if len(args) < 2:
            return 'Пришлите ссылку: /admin market https://polymarket.com/event/... [название]'
        return markets.pin(connect, chat, actor, args[1], ' '.join(text.split()[3:]))
    try:
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            nonce = f'admin:{message_id}' if message_id is not None else None
            reply = handle(db, chat, actor, sub, args[1:], target, nonce)
            db.commit()
            print('Admin', actor, chat, ' '.join(args)[:120], flush=True)
    except sqlite3.IntegrityError:
        return 'Эта команда уже выполнена'
    except ValueError as error:
        return '⚠ ' + str(error)
    except Exception as error:
        print('Admin failed', type(error).__name__, flush=True)
        return '⚠ Не получилось выполнить команду'
    if sub == 'reset' and wake:
        try:
            wake()
        except Exception:
            pass
    return reply


def need_target(target):
    if not target or not target[0]:
        raise ValueError('Ответьте этой командой на сообщение игрока')
    return target


def handle(db, chat, actor, sub, args, target, nonce=None):
    if sub == 'balance':
        u, name = need_target(target)
        safe = bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', chat, u)
        lines = [f'{name} · id {u}', f'Сейф · {money(safe)} ₽']
        for k, unit in club.MONEY.items():
            lines.append(f'{GAMES[k]} · {money(club.wallet(db, chat, k, u)[0])} {unit.lower()}')
        return '\n'.join(lines)

    if sub in ('give', 'take'):
        u, name = need_target(target)
        n = amount_arg(args[0] if args else '')
        reason = ' '.join(args[1:])[:60] or ('Начисление' if sub == 'give' else 'Списание')
        delta = n if sub == 'give' else -n
        bank.ensure(db, chat, u, name)
        bank.log(db, chat, u, int(time.time()), 'award', delta, delta, 'Админ · ' + reason, nonce)
        safe = bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', chat, u)
        return f'{name} · {delta:+,} ₽ · {reason}\nВ сейфе {money(safe)} ₽'.replace(',', ' ')

    if sub == 'chips':
        u, name = need_target(target)
        k = game_arg(args[0] if args else '', list(club.MONEY))
        n = amount_arg(args[1] if len(args) > 1 else '', signed=True)
        bank.ensure(db, chat, u, name)
        # Zero-amount journal line: shows the change in the player's history and blocks a repeat.
        bank.log(db, chat, u, int(time.time()), 'award', n, 0, f'Админ · {GAMES[k]} {n:+}', nonce)
        club.account(db, chat, k, u, name)
        club.transfer(db, chat, k, u, n)
        bank.assets(db, chat, u, k, n)
        return f'{name} · {GAMES[k]} {n:+} → {money(club.wallet(db, chat, k, u)[0])} {club.MONEY[k].lower()}'

    if sub == 'reset':
        k = game_arg(args[0] if args else '', [g for g in GAMES if g not in ('sport', 'markets')])
        if k == 'uno':
            row = db.execute('SELECT state FROM rooms WHERE chat=?', (chat,)).fetchone()
            if not row:
                raise ValueError('Стола Уно в группе ещё нет')
            past = json.loads(row[0])
            new = lobby()
            new['rev'] = past.get('rev', 0) + 1
            db.execute('UPDATE rooms SET state=? WHERE chat=?', (json.dumps(new), chat))
            return 'Стол Уно сброшен, можно садиться заново'
        row = db.execute('SELECT body FROM club_tables WHERE chat=? AND game=?', (chat, k)).fetchone()
        if not row:
            return f'Стол «{GAMES[k]}» и так пуст'
        s = json.loads(row[0])
        refunded = []
        if s.get('phase') == 'game' and k in club.MONEY:
            cost = s['stake'] * s.get('series10', 1)
            for q in s['ps']:
                club.transfer(db, chat, k, q, s.get('_fees11', {}).get(q, cost))
                refunded.append(s['names'].get(q, q))
        new = club.table(k, s['rev'] + 1, s.get('button', 0))
        db.execute('INSERT OR REPLACE INTO club_tables VALUES(?,?,?)', (chat, k, json.dumps(new, ensure_ascii=False, separators=(',', ':'))))
        return f'Стол «{GAMES[k]}» сброшен' + (' · взносы вернулись: ' + ', '.join(refunded) if refunded else '')

    if sub == 'notify':
        if not args:
            off = set(club.muted(db, chat))
            return 'Итоги в чат\n' + '\n'.join(f'{t} · {"выкл" if k in off else "вкл"}' for k, t in GAMES.items())
        k = game_arg(args[0], list(GAMES))
        state = args[1].lower() if len(args) > 1 else ''
        if state not in ('on', 'off', 'вкл', 'выкл'):
            raise ValueError('Добавьте on или off')
        if state in ('off', 'выкл'):
            db.execute('INSERT OR IGNORE INTO club_quiet VALUES(?,?)', (chat, k))
        else:
            db.execute('DELETE FROM club_quiet WHERE chat=? AND game=?', (chat, k))
        return f'{GAMES[k]} · итоги в чат {"выключены" if state in ("off", "выкл") else "включены"}'

    raise ValueError('Неизвестная команда. /admin — список')
