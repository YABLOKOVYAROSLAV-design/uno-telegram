import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from game import TITLES, act, deal, lobby, require, today

TOKEN = os.environ.get("BOT_TOKEN", "")
DB = os.environ.get("DB_PATH", "uno.sqlite")
HTML = Path(__file__).with_name("index.html").read_bytes()


def connect():
    return sqlite3.connect(DB, timeout=15)


def setup():
    with closing(connect()) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS results(id INTEGER PRIMARY KEY, chat INTEGER, room TEXT, rev INTEGER, body TEXT, retry REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS rooms(key TEXT PRIMARY KEY, chat INTEGER UNIQUE, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS scores(chat INTEGER, uid TEXT, name TEXT, wins INTEGER, points INTEGER,
            day TEXT, losses INTEGER, PRIMARY KEY(chat,uid));
        """)


def auth(raw):
    pairs = dict(parse_qsl(raw, strict_parsing=True))
    signature = pairs.pop("hash", "")
    secret = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    body = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    require(hmac.compare_digest(signature, hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()), "Откройте игру из Telegram")
    require(-60 <= time.time() - int(pairs["auth_date"]) <= 86400, "Откройте стол заново")
    user = json.loads(pairs["user"])
    return pairs["start_param"], str(user["id"]), user["first_name"]


def record(db, chat, s):
    for i, p in enumerate(s["places"]):
        db.execute("""INSERT INTO scores VALUES(?,?,?,?,?,?,?) ON CONFLICT(chat,uid) DO UPDATE SET
            name=excluded.name,wins=wins+excluded.wins,points=points+excluded.points,
            losses=(CASE WHEN day=excluded.day THEN losses ELSE 0 END)+excluded.losses,day=excluded.day""",
            (chat,p,s["names"][p],int(i==0),len(s["places"])-i-1,s["day"],int(i==len(s["places"])-1)))


def queue_result(db, chat, key, s):
    places = s["places"]
    lines = ["🏁 Итоги партии"]
    for i, player in enumerate(places, 1):
        lines.append(f'{i}. {s["names"][player]} · {len(places)-i} очк.')
    loser = places[-1]
    losses = db.execute("SELECT losses FROM scores WHERE chat=? AND uid=?", (chat, loser)).fetchone()[0]
    if 1 <= losses < len(TITLES):
        lines.append(f'Новое звание · {s["names"][loser]} — {TITLES[losses]}')
    db.execute("INSERT INTO results(chat,room,rev,body) VALUES(?,?,?,?)",
               (chat, key, s["rev"]+1, "\n".join(lines)))


def publish_results(username):
    while True:
        try:
            with closing(connect()) as db, db:
                row = db.execute("SELECT id,chat,room,rev,body FROM results WHERE retry<=? ORDER BY id LIMIT 1", (time.time(),)).fetchone()
                if row:
                    rid, chat, key, rev, body = row
                    db.execute("UPDATE results SET retry=? WHERE id=?", (time.time()+60,rid))
                    db.commit()
                    keyboard = [[{"text":"Реванш тем же составом","callback_data":f"rematch:{rev}"}],
                                [{"text":"Открыть стол","url":f"https://t.me/{username}?startapp={key}"}]]
                    telegram("sendMessage", {"chat_id":chat,"text":body,"reply_markup":{"inline_keyboard":keyboard}})
                    db.execute("DELETE FROM results WHERE id=?", (rid,))
        except Exception as error:
            print("Result delivery:", type(error).__name__, flush=True)
        time.sleep(2)


def rematch(callback):
    message = callback.get("message", {})
    chat = message.get("chat", {}).get("id")
    player = str(callback["from"]["id"])
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT state FROM rooms WHERE chat=?", (chat,)).fetchone()
        if not row:
            return "Стол не найден"
        past = json.loads(row[0])
        if player not in past["players"]:
            return "Реванш доступен участникам партии"
        if past["phase"] != "done" or callback.get("data") != f'rematch:{past["rev"]}':
            return "Этот реванш уже недоступен. Откройте стол."
        new = lobby()
        new.update(players=past["players"], names=past["names"], rev=past["rev"]+1)
        deal(new)
        db.execute("UPDATE rooms SET state=? WHERE chat=?", (json.dumps(new),chat))
    return "Карты розданы! Нажмите «Открыть стол» под итогами."


def scores(db, chat):
    return [dict(name=n,wins=w,points=pts,losses=l,title=TITLES[min(l,6)]) for n,w,pts,l in
            db.execute("SELECT name,wins,points,CASE WHEN day=? THEN losses ELSE 0 END FROM scores WHERE chat=? ORDER BY wins DESC,points DESC,name",(today(),chat))]


def api(a):
    key, p, name = auth(a["auth"])
    with closing(connect()) as db, db:
        if a["op"] != "view":
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT chat,state FROM rooms WHERE key=?", (key,)).fetchone()
        require(row, "Стол не найден. Отправьте /uno в группе")
        chat, raw = row
        s = json.loads(raw)
        if a["op"] != "view":
            require(a.get("rev") == s["rev"], "Стол изменился. Повторите ход")
            rev = s["rev"]
            if a["op"] == "again":
                require(s["phase"] == "done" and p in s["players"], "Сейчас нельзя начать новую партию")
                s = lobby()
                act(s,p,name,{"op":"join"})
            else:
                act(s,p,name,a)
                if s["phase"] == "done":
                    record(db,chat,s)
                    queue_result(db,chat,key,s)
            s["rev"] = rev + 1
            db.execute("UPDATE rooms SET state=? WHERE key=?", (json.dumps(s),key))
        view = {k:v for k,v in s.items() if k not in ("hands","deck","pile","forced","pending","expelled","expelled_names")}
        pending = s["pending"]
        view["confirmEnd"] = bool(pending and not s["hands"][pending] and len(s["places"]) == len(s["players"])-2)
        if s["phase"] == "lobby" and s["players"][:1] == [p]:
            view["removedPlayers"] = [{"id": uid, "name": s.get("expelled_names", {}).get(uid, f"Игрок {uid}")}
                                      for uid in s.get("expelled", [])]
        view["excluded"] = p in s.get("expelled", [])
        if s["phase"] == "game" and p in s["places"]:
            view["visibleHands"] = {q:h for q,h in s["hands"].items() if q not in s["places"]}
        view.update(me=p,hand=s["hands"].get(p,[]),counts={q:len(h) for q,h in s["hands"].items()},
                    top=s.get("pile",[None])[-1],forced=s.get("forced") if p==s.get("turn") else None,
                    scores=scores(db,chat))
        return view


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send(self,status,data,mime):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.send(200, HTML, "text/html; charset=utf-8")

    def do_POST(self):
        try:
            require(self.path=="/api","Неизвестный адрес")
            size=int(self.headers.get("Content-Length","0"))
            require(0<size<=32768,"Некорректный запрос")
            result=api(json.loads(self.rfile.read(size)))
        except (ValueError,TypeError,KeyError,IndexError) as e:
            self.send(400,json.dumps({"error":str(e)},ensure_ascii=False).encode(),"application/json")
            return
        self.send(200,json.dumps(result).encode(),"application/json")


def telegram(method, data):
    request = Request("https://api.telegram.org/bot"+TOKEN+"/"+method,json.dumps(data).encode(),{"Content-Type":"application/json"})
    try:
        with urlopen(request,timeout=40) as response:
            return json.load(response)["result"]
    except Exception as error:
        status = f"HTTP {error.code}" if isinstance(error, HTTPError) else type(error).__name__
        print(f"Telegram {method}: {status}", flush=True)
        raise


def poll():
    offset=0
    while True:
        try:
            username=telegram("getMe",{})["username"]
            print(f"Telegram connected: @{username}",flush=True)
            threading.Thread(target=publish_results,args=(username,),daemon=True).start()
            break
        except Exception:
            time.sleep(5)
    while True:
        try:
            for u in telegram("getUpdates",{"offset":offset,"timeout":25,"allowed_updates":["message","callback_query"]}):
                if "callback_query" in u:
                    cb = u["callback_query"]
                    answer = rematch(cb)
                    offset = u["update_id"]+1
                    telegram("answerCallbackQuery", {"callback_query_id":cb["id"],"text":answer,"show_alert":True})
                    continue
                m=u.get("message",{})
                match=re.match(r"^/(uno|score|start)(?:@(\w+))?(?:\s|$)",m.get("text",""),re.I)
                if match and (not match[2] or match[2].lower()==username.lower()):
                    chat=m["chat"]["id"]
                    msg={"chat_id":chat}
                    if m["chat"]["type"] not in ("group","supergroup"):
                        msg["text"]="Добавьте меня в группу и отправьте /uno. Таблица группы — /score."
                    else:
                        with closing(connect()) as db, db:
                            db.execute("INSERT OR IGNORE INTO rooms VALUES(?,?,?)",(secrets.token_urlsafe(20),chat,json.dumps(lobby())))
                            key=db.execute("SELECT key FROM rooms WHERE chat=?",(chat,)).fetchone()[0]
                            if match[1].lower()=="score":
                                rows=scores(db,chat)
                                msg["text"]="Таблица Уно · победы / очки / звание сегодня\n"+("\n".join(f'{r["name"]}: {r["wins"]} / {r["points"]} / {r["title"]}' for r in rows)[:3850] or "Пока нет завершённых партий.")
                            else:
                                msg.update(text="Уно · стол вашей группы",reply_markup={"inline_keyboard":[[{"text":"Открыть стол","url":f"https://t.me/{username}?startapp={key}"}]]})
                    telegram("sendMessage",msg)
                offset=u["update_id"]+1
        except Exception:
            time.sleep(3)


if __name__=="__main__":
    if not TOKEN:
        raise SystemExit("Задайте BOT_TOKEN в окружении сервера")
    setup()
    threading.Thread(target=poll,daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT","8080"))),Handler).serve_forever()
