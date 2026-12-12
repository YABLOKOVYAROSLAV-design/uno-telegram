from datetime import date, timedelta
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

from game import TITLES, act, deal, lobby, require, today, paired, balance, pending_finish

TOKEN = os.environ.get("BOT_TOKEN", "")
DB = os.environ.get("DB_PATH", "uno.sqlite")
HTML = Path(__file__).with_name("index.html").read_bytes()


def connect():
    return sqlite3.connect(DB, timeout=15)


def setup():
    with closing(connect()) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS album(chat INTEGER,rev INTEGER,day TEXT,body TEXT,PRIMARY KEY(chat,rev));
        CREATE TABLE IF NOT EXISTS pairs(chat INTEGER,a TEXT,b TEXT,games INTEGER,wins INTEGER,PRIMARY KEY(chat,a,b));

        CREATE TABLE IF NOT EXISTS highlights(chat INTEGER,day TEXT,n INTEGER,play TEXT,PRIMARY KEY(chat,day));
        CREATE TABLE IF NOT EXISTS nightly(chat INTEGER,day TEXT,n INTEGER,PRIMARY KEY(chat,day));
        CREATE TABLE IF NOT EXISTS rounds(chat INTEGER,rev INTEGER,uid TEXT,day TEXT,points INTEGER,win INTEGER,losses INTEGER,PRIMARY KEY(chat,rev,uid));
        CREATE INDEX IF NOT EXISTS rounds_day ON rounds(chat,day);
        CREATE TABLE IF NOT EXISTS bigplays(chat INTEGER,uid TEXT,n INTEGER,PRIMARY KEY(chat,uid));
        CREATE TABLE IF NOT EXISTS peaks(chat INTEGER,uid TEXT,n INTEGER,PRIMARY KEY(chat,uid));
        CREATE TABLE IF NOT EXISTS results(id INTEGER PRIMARY KEY, chat INTEGER, room TEXT, rev INTEGER, body TEXT, retry REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS avatars(chat INTEGER, uid TEXT, photo TEXT, PRIMARY KEY(chat,uid));
        CREATE TABLE IF NOT EXISTS rooms(key TEXT PRIMARY KEY, chat INTEGER UNIQUE, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS scores(chat INTEGER, uid TEXT, name TEXT, wins INTEGER, points INTEGER,
            day TEXT, losses INTEGER, PRIMARY KEY(chat,uid));
        """)


        db.execute("""INSERT INTO peaks SELECT chat,uid,losses FROM scores WHERE true
                   ON CONFLICT(chat,uid) DO UPDATE SET n=MAX(n,excluded.n)""")


        # Older versions recorded places as points and already have day-level highlights.
        for chat, rev, day in db.execute("""SELECT DISTINCT r.chat,r.rev,r.day FROM rounds r
                WHERE NOT EXISTS(SELECT 1 FROM album a WHERE a.chat=r.chat AND a.rev=r.rev)""").fetchall():
            rows=db.execute("""SELECT r.uid,COALESCE(s.name,r.uid) FROM rounds r LEFT JOIN scores s
                ON s.chat=r.chat AND s.uid=r.uid WHERE r.chat=? AND r.rev=? ORDER BY r.points DESC""",(chat,rev)).fetchall()
            entry=dict(names=dict(rows),places=[q for q,_ in rows],winners=[],best={},mode="solo")
            db.execute("INSERT OR IGNORE INTO album VALUES(?,?,?,?)",(chat,rev,day,json.dumps(entry)))


def auth(raw):
    pairs = dict(parse_qsl(raw, strict_parsing=True))
    signature = pairs.pop("hash", "")
    secret = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    body = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    require(hmac.compare_digest(signature, hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()), "Откройте игру из Telegram")
    require(-60 <= time.time() - int(pairs["auth_date"]) <= 86400, "Откройте стол заново")
    user = json.loads(pairs["user"])
    photo = user.get("photo_url", "")
    if not isinstance(photo, str) or not photo.startswith("https://") or len(photo) > 4000:
        photo = ""
    return pairs["start_param"], str(user["id"]), user["first_name"], photo


def record(db, chat, s):
    entry = dict(names=s["names"], places=s["places"], winners=s.get("winners", []),
                 best=s.get("roundBest",{}), mode=s.get("mode","solo"))
    db.execute("INSERT INTO album VALUES(?,?,?,?)",(chat,s["rev"]+1,s["day"],json.dumps(entry)))
    if paired(s):
        for side in (0,1):
            a,b = sorted(p for p in s["players"] if s["teams"][p]==side)
            db.execute("INSERT INTO pairs VALUES(?,?,?,1,?) ON CONFLICT(chat,a,b) DO UPDATE SET games=games+1,wins=wins+excluded.wins",
                       (chat,a,b,int(a in s["winners"])))
        return
    for i, p in enumerate(s["places"]):
        db.execute("""INSERT INTO scores VALUES(?,?,?,?,?,?,?) ON CONFLICT(chat,uid) DO UPDATE SET
            name=excluded.name,wins=wins+excluded.wins,points=points+excluded.points,
            losses=(CASE WHEN day=excluded.day THEN losses ELSE 0 END)+excluded.losses,day=excluded.day""",
            (chat,p,s["names"][p],int(i==0),len(s["places"])-i-1,s["day"],int(i==len(s["places"])-1)))


        losses = db.execute("SELECT losses FROM scores WHERE chat=? AND uid=?",(chat,p)).fetchone()[0]
        db.execute("INSERT INTO rounds VALUES(?,?,?,?,?,?,?)",(chat,s["rev"]+1,p,s["day"],len(s["places"])-i-1,int(i==0),losses))
        db.execute("INSERT INTO peaks VALUES(?,?,?) ON CONFLICT(chat,uid) DO UPDATE SET n=MAX(n,excluded.n)",(chat,p,losses))


def queue_result(db, chat, key, s):
    places = s["places"]
    lines = ["🏁 Итоги партии"]
    if paired(s):
        lines.append("Победила пара · "+" + ".join(s["names"][p] for p in s["winners"]))
    else:
        for i, player in enumerate(places, 1):
            lines.append(f'{i}. {s["names"][player]} · {len(places)-i} очк.')
        loser = places[-1]
        losses = db.execute("SELECT losses FROM scores WHERE chat=? AND uid=?", (chat, loser)).fetchone()[0]
        if 1 <= losses < len(TITLES):
            s["award"] = {"player":loser,"losses":losses,"title":TITLES[losses]}
            lines.append(f'Новое звание · {s["names"][loser]} — {TITLES[losses]}')
    lines.extend(["", "Звания группы · "+s["day"], *rank_lines(db,chat)])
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
                    for pos in range(0,len(body),3000):
                        msg={"chat_id":chat,"text":body[pos:pos+3000]}
                        if pos+3000>=len(body): msg["reply_markup"]={"inline_keyboard":keyboard}
                        telegram("sendMessage",msg)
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
        new = next_round(past, True)
        new["rev"] += 1
        db.execute("UPDATE rooms SET state=? WHERE chat=?", (json.dumps(new),chat))
    return "Карты розданы! Нажмите «Открыть стол» под итогами."


def next_round(past, start):
    new = lobby()
    for k in ("players","names","mode","teams","skin","waiting","rev"):
        if k in past: new[k]=past[k]
    if start:
        deal(new)
        new["turnSince"]=time.time()
    return new


def rank_lines(db,chat):
    return [r["name"]+" · "+r["title"]+" ("+str(r["losses"])+")" for r in scores(db,chat)]


def scores(db, chat):
    return [dict(name=n,wins=w,points=pts,losses=l,title=TITLES[min(l,6)]) for n,w,pts,l in
            db.execute("SELECT name,wins,points,CASE WHEN day=? THEN losses ELSE 0 END FROM scores WHERE chat=? ORDER BY wins DESC,points DESC,name",(today(),chat))]


def report(db, chat, cmd, uid):
    if cmd == "me":
        row = db.execute("SELECT wins FROM scores WHERE chat=? AND uid=?", (chat,uid)).fetchone()
        history = db.execute("SELECT win,losses FROM rounds WHERE chat=? AND uid=? ORDER BY rev", (chat,uid)).fetchall()
        run = best = 0
        for win, _ in history:
            run = run+1 if win else 0
            best = max(best,run)
        peak = db.execute("SELECT n FROM peaks WHERE chat=? AND uid=?", (chat,uid)).fetchone()
        peak = max([peak[0] if peak else 0]+[r[1] for r in history])
        batch = db.execute("SELECT n FROM bigplays WHERE chat=? AND uid=?", (chat,uid)).fetchone()
        return (f"Ваши рекорды · побед всего: {row[0] if row else 0}\n"
                f"С начала подробного учёта: партий {len(history)}, серия побед {best}, "
                f"максимальный сброс {batch[0] if batch else 0}.\n"
                f"Высшее сохранённое звание: {TITLES[min(6,peak)]}")
    day = date.fromisoformat(today()) - timedelta(days=int(cmd=="yesterday"))
    rows = db.execute("""SELECT uid,SUM(points),SUM(win),MAX(losses) FROM rounds
        WHERE chat=? AND day=? GROUP BY uid ORDER BY SUM(points) DESC""",(chat,str(day))).fetchall()
    team_rounds = [json.loads(body) for body, in db.execute("SELECT body FROM album WHERE chat=? AND day=?",(chat,str(day)))]
    team_rounds = [r for r in team_rounds if r.get("mode")=="duo"]
    team_lines = [f"2 на 2 · партий: {len(team_rounds)}"] if team_rounds else []
    for r in team_rounds:
        team_lines.append("Победители · "+" + ".join(r["names"][p] for p in r["winners"]))
    if not rows:
        return "\n".join([f"{day:%d.%m} МСК",*team_lines]) if team_lines else f"{day:%d.%m} · Нет партий в истории вечера."
    names = dict(db.execute("SELECT uid,name FROM scores WHERE chat=?",(chat,)))
    wins = max(r[2] for r in rows)
    top = lambda col, val: ", ".join(names[r[0]] for r in rows if r[col]==val)
    lines = [f"Итоги · {day:%d.%m} МСК · партий: {sum(r[2] for r in rows)}",
             f"Лидеры по очкам: {top(1,rows[0][1])} ({rows[0][1]})",
             f"Лидеры по победам: {top(2,wins)} ({wins})"]
    lines.extend(f"{names[p]} · {pts} очк. · побед {w} · {TITLES[min(6,l)]}" for p,pts,w,l in rows)
    return "\n".join(lines+team_lines)


def wake(chat, name):
    try:
        telegram("sendMessage", {"chat_id":chat, "text":name+", твой ход!"})
    except Exception as error:
        print("Reminder delivery:",type(error).__name__,flush=True)
        raise ValueError("Telegram не подтвердил отправку напоминания") from None


def versus(db, chat, user, opponent):
    if not opponent or opponent == user:
        return "Ответьте командой /versus на сообщение соперника."
    total, ahead = db.execute("""SELECT count(*),sum(a.points>b.points) FROM rounds a JOIN rounds b
        ON a.chat=b.chat AND a.rev=b.rev WHERE a.chat=? AND a.uid=? AND b.uid=?""",(chat,user,opponent)).fetchone()
    if not total:
        return "Пока нет записанных совместных партий."
    return f"Совместных партий: {total}. Вы вышли раньше в {ahead}, соперник — в {total-ahead}."


def eveningcard(db,chat,group):
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    from io import BytesIO
    day=today()
    rows=db.execute("""SELECT r.uid,s.name,sum(r.points),sum(r.win),max(r.losses) FROM rounds r JOIN scores s
         ON r.chat=s.chat AND r.uid=s.uid WHERE r.chat=? AND r.day=? GROUP BY r.uid ORDER BY 3 DESC,4 DESC,2""",(chat,day)).fetchall()
    if not rows:
        return False
    champion,name,points,wins,_=rows[0]
    leaders=[r[1] for r in rows if r[2:4]==(points,wins)]
    maximum=db.execute("SELECT max(n) FROM nightly WHERE chat=? AND day=?",(chat,day)).fetchone()[0]
    im=Image.new("RGB",(900,560),"#17171c")
    draw=ImageDraw.Draw(im)
    def line(x,y,value,size,color="ivory"):
        font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",size)
        text=str(value)
        while len(text)>1 and draw.textlength(text,font=font)>855-x:
            text=text[:-2]+"…"
        draw.text((x,y),text,font=font,fill=color)
    for i,c in enumerate(["#ed3951","#ffce43","#4089ff","#33bc79"]):
        draw.rectangle((225*i,0,225*(i+1),14),fill=c)
    line(40,40,group,30);line(40,95,"КЛУБНЫЙ БИЛЕТ   /   "+day,22,"#ffcf53")
    draw.ellipse((45,174,185,314),fill="#593757");line(88,209,name[0],52)
    try:
        photos=telegram("getUserProfilePhotos",{"user_id":champion,"limit":1})["photos"]
        if photos:
            file=telegram("getFile",{"file_id":photos[0][0]["file_id"]})
            with urlopen("https://api.telegram.org/file/bot"+TOKEN+"/"+file["file_path"],timeout=5) as response:
                pic=ImageOps.fit(Image.open(BytesIO(response.read(2_000_000))).convert("RGB"),(140,140))
            mask=Image.new("L",pic.size);ImageDraw.Draw(mask).ellipse((0,0,139,139),fill=255);im.paste(pic,(45,174),mask)
    except Exception:
        pass
    line(215,178,"Лидеры вечера" if len(leaders)>1 else "Игрок вечера",24)
    line(215,225,", ".join(leaders),40);line(215,293,f"Очков: {points}   Побед: {wins}",23)
    line(40,367,f"Партий: {sum(r[3] for r in rows)}    •    Макс. сброс: {maximum or '—'}",27)
    peak=max(rows,key=lambda r:r[4])
    if peak[4]:
        draw.rounded_rectangle((36,435,864,527),16,fill="#09090b",outline="#dcb758",width=3)
        line(55,450,TITLES[min(6,peak[4])]+" · "+peak[1],23,"#ffdb72")
        if peak[4]>=6:line(55,487,"●   ●   ●   ●   ●   ●",19,"#ffdb72")
    highlight=db.execute("SELECT play FROM highlights WHERE chat=? AND day=?",(chat,day)).fetchone()
    if highlight:
        play=json.loads(highlight[0])
        symbol={"D":"+2","F":"+4","R":"разворот","C":"смена цвета","S":"пропуск"}.get(play["cards"][0][1],play["cards"][0][1])
        line(40,405,f'Ход вечера · {play["name"]} · {len(play["cards"])} × {symbol}',19,"#ffd456")
    output=BytesIO();im.save(output,format="PNG")
    boundary=secrets.token_hex(16)
    payload=(f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat}\r\n'
             f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="club.png"\r\nContent-Type: image/png\r\n\r\n').encode()+output.getvalue()+f'\r\n--{boundary}--\r\n'.encode()
    req=Request("https://api.telegram.org/bot"+TOKEN+"/sendPhoto",payload,{"Content-Type":"multipart/form-data; boundary="+boundary})
    with urlopen(req,timeout=30) as res:
        return bool(json.load(res)["ok"])


def transition(s,p,name,a,db,chat):
    op = a["op"]
    old_phase = s["phase"]
    old_turn = s.get("turn")
    old_penalty = s.get("penalty")
    pending=s.get("pending")
    old_direction=s.get("direction",1)
    if op=="catch" and not pending and s.get("missedUno"):
        raise ValueError("Следующий ход уже начался")
    amount = len(s["hands"].get(p,[]))
    waiting = s.get("waiting",{})
    host=s["players"][:1]==[p]
    if op in ("rematch","regroup"):
        require(old_phase=="done" and p in s["players"],"Реванш доступен участникам")
        new=next_round(s,op=="rematch")
        s.clear()
        s.update(new)
        return
    if op in ("mode","team","shuffle","skin"):
        require(old_phase=="lobby" and p in s["players"],"Только за столом в лобби")
        require(host or op=="team","Только ведущий")
        if op=="mode":
            mode=a.get("mode")
            require(mode in ("solo","duo") and (mode=="solo" or len(s["players"])<=4),"Для парного режима максимум четверо")
            s["mode"]=mode
            balance(s)
        elif op=="skin":
            n=db.execute("SELECT COUNT(*) FROM album WHERE chat=?",(chat,)).fetchone()[0]
            key=a.get("skin")
            require(key in ("club","night","gold") and n>={"club":0,"night":3,"gold":10}[key],"Рубашка пока закрыта")
            s["skin"]=key
        else:
            require(paired(s),"Выберите парный режим")
            balance(s,op=="shuffle")
            if op=="team":
                side=a.get("side")
                require(side in (0,1),"Выберите пару")
                if s["teams"][p]!=side:
                    other=[q for q in s["players"] if s["teams"][q]==side]
                    if len(other)==2:
                        require(host and a.get("swap") in other,"Оба места заняты")
                        s["teams"][a["swap"]]=1-side
                    s["teams"][p]=side
        return
    if op in ("leave","handover"):
        require(old_phase=="lobby" and p in s["players"],"Доступно участникам лобби")
        if op=="leave":
            s["players"].remove(p)
            s["names"].pop(p)
        else:
            target=a.get("target")
            require(s["players"][0]==p and target in s["players"] and target!=p,"Выберите нового ведущего")
            s["players"].remove(target)
            s["players"].insert(0,target)
        return
    if op=="pause":
        require(old_phase=="game" and s["players"][0]==p,"Пауза доступна ведущему")
        now=time.time()
        if s.get("paused"):
            s["turnSince"]+=now-s.pop("paused")
        else:
            s["paused"]=now
        return
    if s.get("paused") and op in ("play","draw","confirm","catch","remind"):
        raise ValueError("Игра на паузе")
    if op in ("watch","queue"):
        require(old_phase=="game" and p not in s["players"] and p not in s.get("expelled",[]),"Только для зрителей")
        viewers = s.setdefault("viewers",{})
        viewers[p] = True
        if op=="queue":
            require(p in waiting or len(waiting)<9,"Очередь заполнена")
            waiting[p]=name
            s["waiting"]=waiting
        return
    if op=="remind":
        require(old_phase=="game" and p in s["players"] and old_turn!=p,"Сейчас нельзя позвать игрока")
        require(time.time()-s.get("turnSince",time.time())>=60 and not s.get("reminded"),"Напоминание уже отправлено или минута ещё не прошла")
        s["reminded"]=True
        return
    if op=="again":
        require(old_phase=="done" and p in s["players"],"Партия ещё идёт")
        rev=s["rev"]
        s.clear()
        s.update(lobby(),rev=rev)
        act(s,p,name,{"op":"join"})
    else:
        act(s,p,name,a)
    if op in ("again","reset_lobby"):
        for q,n in waiting.items():
            if q not in s["players"] and len(s["players"])<10:
                act(s,q,n,{"op":"join"})
        return
    if old_phase!="game" and s["phase"]!="game":
        return
    if op=="play" and len(s["hands"][p])<amount:
        cards=a["cards"]
        if len(cards)>len(s.get("roundBest",{}).get("cards",[])):
            s["roundBest"]=dict(name=name,cards=cards)
        if cards[0][1] in ("F","D"):
            s["chain"]=(s.get("chain",[]) if old_penalty else [])+[name]
        else:
            s.pop("chain",None)
        db.execute("""INSERT INTO bigplays VALUES(?,?,?) ON CONFLICT(chat,uid)
                   DO UPDATE SET n=MAX(n,excluded.n)""",(chat,p,len(cards)))
        db.execute("INSERT INTO nightly VALUES(?,?,?) ON CONFLICT(chat,day) DO UPDATE SET n=MAX(n,excluded.n)",(chat,today(),len(cards)))
        action = ("переводит +" + str(old_penalty)) if old_penalty else f"сбрасывает карт: {len(cards)}"
        text=f"{name} {action}"
        if cards[0][1]=="S": text+=f" · пропусков: {len(cards)}"
    else:
        cards=[]
        text=s["notice"]
        if op=="draw": text=name+" берёт карту"
    if s.get("turn") and s["phase"]=="game":
        text+=" → ходит "+s["names"][s["turn"]]
    if op in ("play","draw","confirm"):
        s["missedUno"]=bool(pending)
    event=dict(id=s["rev"]+1,op=op,p=p,text=text,cards=cards,
               uno=bool(cards and a.get("uno")),color=s.get("color"),at=time.time())
    if cards:
        if s.get("chain"):
            event["text"] += " · "+" → ".join(s["chain"])+" · штраф "+str(s["penalty"])
        event.update(name=name,direction=s.get("direction",1),turned=old_direction!=s.get("direction",1))
        if cards[0][1]=="S":
            active=[q for q in s["players"] if s["hands"][q]]
            idx=s["players"].index(p)
            event["skips"]=[]
            for _ in cards:
                if not active: break
                while True:
                    idx=(idx+s["direction"])%len(s["players"])
                    if s["players"][idx] in active: break
                event["skips"].append(s["players"][idx])
        db.execute("""INSERT INTO highlights VALUES(?,?,?,?) ON CONFLICT(chat,day) DO UPDATE SET
            n=excluded.n,play=excluded.play WHERE excluded.n>highlights.n""",
            (chat,today(),len(cards),json.dumps(event)))
    if op=="draw" and len(s["hands"][p])>amount:
        event["drawn"]=s["hands"][p][-1]
        event["slot"]=len(s["hands"][p])-1
    if op=="catch":
        event["caught"]=pending
    events=s.setdefault("events",[])
    events.append(event)
    s["events"]=events[-32:]
    if old_turn!=s.get("turn") or op in ("start","play") or (op=="draw" and old_penalty and not s.get("penalty")):
        s["turnSince"]=time.time()
        s["reminded"]=False

def api(a):
    key, p, name, photo = auth(a["auth"])
    with closing(connect()) as db, db:
        if a["op"] not in ("view","album"):
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT chat,state FROM rooms WHERE key=?", (key,)).fetchone()
        require(row, "Стол не найден. Отправьте /uno в группе")
        chat, raw = row
        s = json.loads(raw)
        if a["op"]=="album":
            entries=[dict(day=d,**json.loads(body)) for d,body in db.execute("SELECT day,body FROM album WHERE chat=? ORDER BY rev DESC LIMIT 100",(chat,))]
            return {"entries":entries}
        day=today()
        if a["op"]=="view" and a.get("known")==s["rev"] and a.get("day")==day:
            return dict(unchanged=True,serverNow=time.time())
        if s["phase"]=="game" and "turnSince" not in s:
            s["turnSince"]=time.time()
            db.execute("UPDATE rooms SET state=? WHERE key=? AND state=?", (json.dumps(s),key,raw))
        if a["op"] != "view":
            require(a.get("rev") == s["rev"], "Стол изменился. Повторите ход")
            rev = s["rev"]
            was = s["phase"]
            transition(s,p,name,a,db,chat)
            if paired(s): balance(s)
            for uid in s["players"]:
                db.execute("INSERT INTO scores VALUES(?,?,?,0,0,?,0) ON CONFLICT(chat,uid) DO UPDATE SET name=excluded.name WHERE name<>excluded.name",(chat,uid,s["names"][uid],day))
            if was!="done" and s["phase"]=="done":
                record(db,chat,s)
                queue_result(db,chat,key,s)
            s["rev"] = rev + 1
            db.execute("UPDATE rooms SET state=? WHERE key=?", (json.dumps(s),key))
        view = {k:v for k,v in s.items() if k not in ("hands","deck","pile","forced","pending","expelled","expelled_names","viewers","waiting")}
        view["events"]=[{k:v for k,v in e.items() if k not in ("drawn","slot") or e["p"]==p} for e in s.get("events",[])]
        if s["phase"]=="done":
            view["records"]=dict(db.execute("SELECT uid,n FROM bigplays WHERE chat=?",(chat,)))
            highlight=db.execute("SELECT play FROM highlights WHERE chat=? AND day=?",(chat,s.get("day",today()))).fetchone()
            if highlight: view["highlight"]=json.loads(highlight[0])
        pending = s["pending"]
        view["confirmEnd"] = pending_finish(s)
        if s["phase"] == "lobby" and s["players"][:1] == [p]:
            view["removedPlayers"] = [{"id": uid, "name": s.get("expelled_names", {}).get(uid, f"Игрок {uid}")}
                                      for uid in s.get("expelled", [])]
        view["excluded"] = p in s.get("expelled", [])
        view["date"]=day
        view["completed"]=db.execute("SELECT count(*) FROM album WHERE chat=?",(chat,)).fetchone()[0]
        if paired(s):
            view["pairScores"]=[dict(a=a,b=b,games=n,wins=w) for a,b,n,w in db.execute("SELECT a,b,games,wins FROM pairs WHERE chat=? ORDER BY wins DESC",(chat,))]
            view["pairNames"]=dict(db.execute("SELECT uid,name FROM scores WHERE chat=?",(chat,)))
        if paired(s) and p in s["players"] and s["phase"]=="game":
            partner=next(q for q in s["players"] if q!=p and s["teams"][q]==s["teams"][p])
            view.update(partner=partner,partnerHand=s["hands"][partner])
        elif not paired(s) and s["phase"] == "game" and p in s["places"]:
            view["visibleHands"] = {q:h for q,h in s["hands"].items() if q not in s["places"]}
        avatars = dict(db.execute("SELECT uid,photo FROM avatars WHERE chat=?", (chat,)))
        if p in s["players"] and avatars.get(p, "") != photo:
            db.execute("INSERT OR REPLACE INTO avatars VALUES(?,?,?)", (chat,p,photo))
            avatars[p] = photo
        view["avatars"] = {uid: avatars[uid] for uid in s["players"] if avatars.get(uid)}
        view.update(me=p,hand=s["hands"].get(p,[]),counts={q:len(h) for q,h in s["hands"].items()},
                    top=s.get("pile",[None])[-1],forced=s.get("forced") if p==s.get("turn") else None,
                    scores=scores(db,chat))
        view.update(watching=p in s.get("viewers",{}),queued=p in s.get("waiting",{}),
                    previous=s.get("pile",[])[-3:-1],serverNow=time.time())
        view["titles"]={uid:TITLES[min(6,n)] for uid,n in db.execute("SELECT uid,losses FROM scores WHERE chat=? AND day=? AND losses>0",(chat,today())) if uid in s["players"]}
        view["titles"]={q:view["titles"].get(q,TITLES[0]) for q in s["players"]}
        if a["op"]=="remind":
            db.commit()
            wake(chat,s["names"][s["turn"]])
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
                match=re.match(r"^/(uno|score|start|today|yesterday|me|versus|eveningcard|ranks)(?:@(\w+))?(?:\s|$)",m.get("text",""),re.I)
                if match and (not match[2] or match[2].lower()==username.lower()):
                    chat=m["chat"]["id"]
                    msg={"chat_id":chat}
                    if m["chat"]["type"] not in ("group","supergroup"):
                        msg["text"]="Добавьте меня в группу и отправьте /uno. Таблица группы — /score."
                    else:
                        with closing(connect()) as db, db:
                            db.execute("INSERT OR IGNORE INTO rooms VALUES(?,?,?)",(secrets.token_urlsafe(20),chat,json.dumps(lobby())))
                            key=db.execute("SELECT key FROM rooms WHERE chat=?",(chat,)).fetchone()[0]
                            if match[1].lower()=="versus":
                                msg["text"]=versus(db,chat,str(m["from"]["id"]),str(m.get("reply_to_message",{}).get("from",{}).get("id","")))
                            elif match[1].lower()=="eveningcard":
                                db.commit()
                                try:
                                    posted=eveningcard(db,chat,m["chat"].get("title","ПАДОНКИ · 2028"))
                                    msg["text"]="" if posted else "Сегодня ещё нет завершённых партий."
                                except Exception:
                                    msg["text"]="Не удалось отправить картинку. Попробуйте /eveningcard ещё раз."
                            elif match[1].lower() in ("today","yesterday","me"):
                                msg["text"]=report(db,chat,match[1].lower(),str(m["from"]["id"]))
                            elif match[1].lower()=="ranks":
                                msg["text"]="Звания группы · "+today()+"\n"+("\n".join(rank_lines(db,chat)) or "Пока нет игроков")
                            elif match[1].lower()=="score":
                                rows=scores(db,chat)
                                msg["text"]="Таблица Уно · победы / очки / звание сегодня\n"+("\n".join(f'{r["name"]}: {r["wins"]} / {r["points"]} / {r["title"]}' for r in rows)[:3850] or "Пока нет завершённых партий.")
                            else:
                                msg.update(text="Уно · стол вашей группы",reply_markup={"inline_keyboard":[[{"text":"Открыть стол","url":f"https://t.me/{username}?startapp={key}"}]]})
                    body=msg["text"]
                    for pos in range(0,len(body),3000):
                        telegram("sendMessage",{**msg,"text":body[pos:pos+3000]})
                offset=u["update_id"]+1
        except Exception:
            time.sleep(3)


if __name__=="__main__":
    if not TOKEN:
        raise SystemExit("Задайте BOT_TOKEN в окружении сервера")
    setup()
    threading.Thread(target=poll,daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT","8080"))),Handler).serve_forever()
