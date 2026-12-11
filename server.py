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

from game import TITLES, act, lobby, require, today

TOKEN = os.environ.get("BOT_TOKEN", "")
DB = os.environ.get("DB_PATH", "uno.sqlite")
HTML = Path(__file__).with_name("index.html").read_bytes()


def connect():
    return sqlite3.connect(DB, timeout=15)


def setup():
    with closing(connect()) as db, db:
        db.executescript("""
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
            s["rev"] = rev + 1
            db.execute("UPDATE rooms SET state=? WHERE key=?", (json.dumps(s),key))
        view = {k:v for k,v in s.items() if k not in ("hands","deck","pile","forced")}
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
            print(f"Telegram connected: @{username}", flush=True)
            break
        except Exception:
            time.sleep(5)
    while True:
        try:
            for u in telegram("getUpdates",{"offset":offset,"timeout":25,"allowed_updates":["message"]}):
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
        except Exception as error:
            print(f"Telegram polling: {type(error).__name__}", flush=True)
            time.sleep(3)


if __name__=="__main__":
    if not TOKEN:
        raise SystemExit("Задайте BOT_TOKEN в окружении сервера")
    setup()
    threading.Thread(target=poll,daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT","8080"))),Handler).serve_forever()
