from datetime import date, timedelta
import club,sport,bank,admin,markets,panel,stocks,business,economy,tourney,season,duel,bazaar,telemetry
import hashlib
import gzip
from functools import lru_cache
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
import asyncio
from aiohttp import web, WSMsgType
from game import manager, rng
from pathlib import Path
from urllib.parse import parse_qsl
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from game import TITLES, act, deal, lobby, require, today, paired, balance, pending_finish

TOKEN = os.environ.get("BOT_TOKEN", "")
DB = os.environ.get("DB_PATH", "uno.sqlite")
DEPTH = Path(__file__).with_name("depth.html").read_bytes()
P30_CSS = Path(__file__).with_name("design-system.css").read_bytes()
P30_UI = Path(__file__).with_name("ui.js").read_bytes()
P31_RENDERER = Path(__file__).with_name("uno-renderer.js").read_bytes()


def game_page(filename, *, depth=True):
    page = Path(__file__).with_name(filename).read_bytes()
    marker = b'<html lang="ru" data-p30-page="' + filename.removesuffix(".html").encode() + b'">'
    page = page.replace(b'<html lang="ru">', marker, 1)
    end = b"</body>" if b"</body>" in page else b"</html>"
    design = b'<style id="p30-design-system">' + P30_CSS + b"</style>"
    ui = b'<script id="p30-ui">' + P30_UI + b"</script>"
    renderer = b'<script id="p31-uno-renderer">' + P31_RENDERER + b"</script>" if filename == "index.html" else b""
    if filename in ("business.html","sport.html"):
        module = Path(__file__).with_name(filename.replace(".html","-world.js")).read_bytes()
        if filename == "business.html":
            for extra in ("board.js", "treasury.js", "expansion.js"):
                module += b"\n;\n" + Path(__file__).with_name(extra).read_bytes()
        page = page.replace(b"/* WORLD */", module, 1)
        design += b"<style>" + Path(__file__).with_name("world.css").read_bytes() + b"</style>"
    return page.replace(end, (DEPTH if depth else b"") + design + renderer + ui + end, 1)


HTML = game_page("index.html")


# One process owns the Telegram poller and the room notification registry.
wait_lock = threading.Lock()
listeners = {}


class LoopSignal:
    """Wakes an asyncio waiter from any thread."""
    def __init__(self):
        self.loop=asyncio.get_running_loop()
        self.event=asyncio.Event()

    def set(self):
        try:self.loop.call_soon_threadsafe(self.event.set)
        except RuntimeError:pass


WAITS_PER_USER=4
waiting_users={}


def wake_views(key):
    with wait_lock:
        for signal in listeners.get(key, ()):
            signal.set()
    broadcast(key,"change")


def room_rev(key):
    with closing(connect()) as db:
        row = db.execute("SELECT json_extract(state,'$.rev') FROM rooms WHERE key=?", (key,)).fetchone()
    return row and row[0]


async def await_revision(key, known, user):
    """Long-poll without holding a worker thread: waiting views sit on the event loop,
    so dropped connections cannot fill the thread pool and freeze every request."""
    with wait_lock:
        if waiting_users.get(user,0)>=WAITS_PER_USER:
            return
        waiting_users[user]=waiting_users.get(user,0)+1
        signal=LoopSignal()
        listeners.setdefault(key, set()).add(signal)
    try:
        # Register before reading, so a commit between the check and wait cannot be lost.
        if await asyncio.to_thread(room_rev,key)==known:
            try:await asyncio.wait_for(signal.event.wait(),16)
            except asyncio.TimeoutError:pass
    finally:
        with wait_lock:
            listeners[key].discard(signal)
            if not listeners[key]:
                del listeners[key]
            waiting_users[user]-=1
            if not waiting_users[user]:
                del waiting_users[user]


def wait_for_revision(key, known):
    signal = threading.Event()
    with wait_lock:
        listeners.setdefault(key, set()).add(signal)
    try:
        # Register before reading, so a commit between the check and wait cannot be lost.
        with closing(connect()) as db:
            row = db.execute("SELECT json_extract(state,'$.rev') FROM rooms WHERE key=?", (key,)).fetchone()
        if row and row[0] == known:
            signal.wait(16)
    finally:
        with wait_lock:
            listeners[key].remove(signal)
            if not listeners[key]:
                del listeners[key]


def connect():
    return sqlite3.connect(DB, timeout=15)


import zlib
from collections import Counter

def snapshot(db,chat,s,op,p):
    rev=s["rev"]+1
    if op in ("reset_lobby","again","regroup") or (op in ("start","rematch") and s["phase"]=="game"):
        db.execute("DELETE FROM frames WHERE chat=? AND match=0",(chat,))
    if s["phase"]=="lobby":return
    if op in ("start","rematch") or "clock" not in s:
        s.update(clock=time.time(),moves=0,longest=0)
    if op not in ("start","rematch","draw","play","confirm","catch"):return
    event=next((e for e in reversed(s.get("events",[])) if e["id"]==rev),{})
    if op in ("play","draw","catch"):
        s["moves"]+=1
    s["longest"]=max(s["longest"],len(s.get("chain",[])))
    if op=="play" and event.get("cards"):
        for code in event["cards"]:
            m=s.setdefault("analytics",{}).setdefault(p,{});m[code]=m.get(code,0)+1
        if s.get("penalty"):
            if len(s.get("chain",[]))>1:
                key=s["turn"]+":"+p
                m=s.setdefault("transfers",{});m[key]=m.get(key,0)+1
    if op=="catch" and event.get("caught"):
        q=event["caught"];m=s.setdefault("caughtCount",{});m[q]=m.get(q,0)+1
    frame=dict(hands=s["hands"],top=s["pile"][-1],color=s["color"],op=op,p=p,
        text=event.get("text","Раздача"),turn=s["turn"],cards=event.get("cards",[]))
    db.execute("INSERT INTO frames VALUES(?,0,?,?)",(chat,rev,zlib.compress(json.dumps(frame,ensure_ascii=False).encode(),1)))
    if s["phase"]!="done":return
    s.update(duration=max(0,int(time.time()-s["clock"])),film=rev)
    db.execute("UPDATE frames SET match=? WHERE chat=? AND match=0",(rev,chat))
    db.execute("DELETE FROM frames WHERE chat=? AND match>0 AND match NOT IN (SELECT DISTINCT match FROM frames WHERE chat=? ORDER BY match DESC LIMIT 40)",(chat,chat))
    if paired(s):return
    for q in s["players"]:
        old=db.execute("SELECT data FROM details WHERE chat=? AND uid=?",(chat,q)).fetchone()
        data=json.loads(old[0]) if old else {}
        for k,values in [('cards',s.get('analytics',{}).get(q,{})),('rivals',{i.split(':')[1]:v for i,v in s.get('transfers',{}).items() if i.startswith(q+':')})]:
            data[k]=dict(Counter(data.get(k,{}))+Counter(values))
        data["caught"]=data.get("caught",0)+s.get("caughtCount",{}).get(q,0)
        data["time"]=data.get("time",0)+s["duration"]
        db.execute("INSERT OR REPLACE INTO details VALUES(?,?,?)",(chat,q,json.dumps(data)))

def movies(db,chat,p,target):
    films=[]
    for rev,day,body in db.execute("SELECT rev,day,body FROM album WHERE chat=? AND EXISTS (SELECT 1 FROM frames WHERE chat=album.chat AND match=album.rev) ORDER BY rev DESC LIMIT 40",(chat,)):
        item=json.loads(body)
        if p not in item["names"]:continue
        if target==rev:
            item["frames"]=[json.loads(zlib.decompress(b)) for b, in db.execute("SELECT data FROM frames WHERE chat=? AND match=? ORDER BY rev",(chat,rev))]
            return item
        films.append(dict(day=day,rev=rev,name=item["names"][(item["winners"] or item["places"])[0]],mode=item['mode']))
    require(not target,"Запись доступна только участникам последних 40 партий")
    return dict(films=films)

def analytics(db,chat,days):
    require(days in (0,-1,1,7,30),"Выберите период")
    start=(date.fromisoformat(today())-timedelta(days=1 if days==-1 else max(0,days-1))).isoformat()
    end=start if days==-1 else today()
    people={q:dict(id=q,name=n,wins=0,points=0,places=[],trend=[],title=TITLES[min(6,l)] if day==today() else TITLES[0],total=[w,t]) for q,n,w,t,day,l in db.execute("SELECT uid,name,wins,points,day,losses FROM scores WHERE chat=?",(chat,))}
    last=None
    for rev,q,pts,win,place in db.execute("""SELECT a.rev,a.uid,a.points,a.win,1+(SELECT count(*) FROM rounds b WHERE b.chat=a.chat AND b.rev=a.rev AND b.points>a.points)
      FROM rounds a WHERE a.chat=? AND (?=0 OR a.day BETWEEN ? AND ?) ORDER BY a.rev""",(chat,days,start,end)):
        if q not in people:continue
        row=people[q];row["wins"]+=win;row["points"]+=pts;row["places"].append([place,not pts])
        if win:last=row["name"]
        row["trend"].append(row["points"])
    for row in people.values():
        loss=good=bad=ok=0
        for _,bottom in row["places"]:
            loss=loss+1 if bottom else 0;good=good+1 if not bottom else 0
            bad=max(bad,loss);ok=max(ok,good)
        n=len(row["places"])
        row.update(games=n,lossRun=bad,unbeaten=ok,rate=round(row["wins"]*100/n) if n else 0,trend=row["trend"][-32:],places=[m for m,_ in row["places"][-10:]])
        if days==0:row["wins"],row["points"]=row["total"]
    return dict(rows=sorted(people.values(),key=lambda r:(-r['wins'],-r['points'],r['name'])),last=last)

def backup():
    if DB==":memory:":return
    dest=Path(DB).resolve().parent/"p28-backups";dest.mkdir(exist_ok=True)
    file=dest/(today()+".sqlite")
    if file.exists() and time.time()-file.stat().st_mtime<1800:return
    tmp=dest/"next.tmp"
    with closing(connect()) as source,closing(sqlite3.connect(tmp)) as copy:
        source.backup(copy,pages=128)
        if copy.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("SQLite check")
    tmp.replace(file)
    for old in sorted(dest.glob("????-??-??.sqlite"))[:-3]:old.unlink()

def backups():
    while True:
        time.sleep(1800)
        try:
            backup()
            economy.review(connect,club_folder(),int(time.time()))
        except Exception as e:print("Backup failed",type(e).__name__,flush=True)


def club_folder():
    return Path(DB).resolve().parent/'p28-backups'/'economy37'


def economy_boot():
    if os.getenv('CLUB37_CUTOVER')=='2026-12-21-all-post':
        economy.launch(connect,club_folder(),None,True)
    with closing(connect()) as db:
        active=db.execute('SELECT count(*) FROM economy37').fetchone()[0]
        print('Club37 | ready | groups',active,flush=True)


def badge(chat,a):
    from PIL import Image,ImageDraw,ImageFont,ImageOps
    from io import BytesIO
    im=Image.new("RGB",(720,460),"#101220");d=ImageDraw.Draw(im)
    col=["gold","#bcc1c8","#6bd99a","#6f9aff","#ca87fa","#ff6464","#f6d582"][min(6,a['losses'])]
    for i in range(3):d.rounded_rectangle((14+i*6,14+i*6,705-i*6,445-i*6),24,outline=col)
    def label(y,t,size):
        while size>14:
            f=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',size)
            if d.textlength(t,font=f)<630:break
            size-=1
        d.text((360,y),t,font=f,anchor="mm",fill=col)
    label(57,'P28    /    PRIVATE CARD CLUB',21)
    label(170,a['name'][0],78)
    try:
        photos=telegram("getUserProfilePhotos",{"user_id":a["player"],"limit":1})["photos"]
        if photos:
            file=telegram("getFile",{"file_id":photos[0][-1]["file_id"]})
            with urlopen("https://api.telegram.org/file/bot"+TOKEN+"/"+file["file_path"],timeout=5) as response:
                pic=ImageOps.fit(Image.open(BytesIO(response.read(2500000))).convert("RGB"),(160,160))
            mask=Image.new("L",pic.size);ImageDraw.Draw(mask).ellipse((0,0,159,159),fill=255);im.paste(pic,(280,88),mask)
    except Exception:pass
    d.ellipse((277,85,442,250),outline=col,width=3)
    label(284,a['name'][:32],28);label(342,a['title'],38);label(398,"Поражений за день · "+str(a['losses']),22)
    output=BytesIO();im.save(output,format="PNG")
    boundary=secrets.token_hex(16)
    payload=(f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat}\r\n'
             f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="club.png"\r\nContent-Type: image/png\r\n\r\n').encode()+output.getvalue()+f'\r\n--{boundary}--\r\n'.encode()
    req=Request("https://api.telegram.org/bot"+TOKEN+"/sendPhoto",payload,{"Content-Type":"multipart/form-data; boundary="+boundary})
    with urlopen(req,timeout=30) as res:
        return bool(json.load(res)["ok"])


import casino

def setup():
    with closing(connect()) as db, db:
        club.schema(db)
        sport.schema(db)
        markets.schema(db)
        business.schema(db)
        stocks.schema(db)
        bank.schema(db)
        casino.schema(db)
        panel.schema(db)
        db.executescript("""
        CREATE TABLE IF NOT EXISTS frames(chat INTEGER,match INTEGER,rev INTEGER,data BLOB,PRIMARY KEY(chat,match,rev));
        CREATE TABLE IF NOT EXISTS details(chat INTEGER,uid TEXT,data TEXT,PRIMARY KEY(chat,uid));
        CREATE TABLE IF NOT EXISTS moment_votes(chat INTEGER,rev INTEGER,uid TEXT,choice INTEGER,PRIMARY KEY(chat,rev,uid));
        CREATE TABLE IF NOT EXISTS personal(chat INTEGER,uid TEXT,body TEXT,PRIMARY KEY(chat,uid));
        CREATE TABLE IF NOT EXISTS album(chat INTEGER,rev INTEGER,day TEXT,body TEXT,PRIMARY KEY(chat,rev));
        CREATE TABLE IF NOT EXISTS pairs(chat INTEGER,a TEXT,b TEXT,games INTEGER,wins INTEGER,PRIMARY KEY(chat,a,b));

        CREATE TABLE IF NOT EXISTS highlights(chat INTEGER,day TEXT,n INTEGER,play TEXT,PRIMARY KEY(chat,day));
        CREATE TABLE IF NOT EXISTS nightly(chat INTEGER,day TEXT,n INTEGER,PRIMARY KEY(chat,day));
        CREATE TABLE IF NOT EXISTS rounds(chat INTEGER,rev INTEGER,uid TEXT,day TEXT,points INTEGER,win INTEGER,losses INTEGER,PRIMARY KEY(chat,rev,uid));
        CREATE INDEX IF NOT EXISTS player_history ON rounds(chat,uid,rev);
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


def signed(raw):
    """Checks the Mini App signature only: who opened which table. auth() also checks group membership."""
    require(bool(TOKEN), "Авторизация недоступна")
    require(isinstance(raw, str) and len(raw)<=16384, "Некорректная авторизация")
    fields = parse_qsl(raw, strict_parsing=True, max_num_fields=64)
    pairs = dict(fields)
    require(len(fields)==len(pairs), "Некорректная авторизация")
    signature = pairs.pop("hash", "")
    secret = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    body = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    require(hmac.compare_digest(signature, hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()), "Откройте игру из Telegram")
    require(-60 <= time.time() - int(pairs["auth_date"]) <= 86400, "Откройте стол заново")
    user = json.loads(pairs["user"])
    photo = user.get("photo_url", "")
    if not isinstance(photo, str) or not photo.startswith("https://") or len(photo) > 4000:
        photo = ""
    return re.sub(r"(?:_film_[0-9]+|_p28_(?:home|city|durak|poker|nard|mafia|21|bag|duel_[0-9]+|season|casino|bank|exchange|transactions|missions|shop|card|rich|profile|settings|achievements|uno|sport|sportlive|markets|stocks|business|admin))$","",pairs["start_param"]), str(user["id"]), user["first_name"], photo


# Group membership (since the audit of 24.12.2026). A room key travels in the Mini App link, so anyone who gets
# the link could open the club and receive the 200 000 ₽ start. Every request now also asks Telegram whether the
# player is in the group that owns the room. Players the club already knows pass without asking; only new
# accounts are checked. Answers are cached: a member for a few hours, a non-member for a minute, so someone
# who has just joined gets in quickly.
MEMBER_TTL = 3 * 3600
OUTSIDER_TTL = 60
UNSURE_TTL = 300
NOT_MEMBER = "Клуб открыт только участникам группы. Вступи в группу и открой раздел заново"
members = {}
members_lock = threading.Lock()


def known(chat, uid):
    """Has this player been in the club before (a wallet or a finished Uno match)?"""
    with closing(connect()) as db:
        return bool(db.execute("SELECT 1 FROM b11_user WHERE c=? AND u=? UNION ALL SELECT 1 FROM scores WHERE chat=? AND uid=? LIMIT 1",
                               (chat, uid, chat, uid)).fetchone())


def refusal(error):
    """(description, migrate_to_chat_id) from a Telegram error response, as far as it can be read."""
    try:
        body = json.loads(error.read() or b"{}")
    except Exception:
        body = {}
    return str(body.get("description", "")), (body.get("parameters") or {}).get("migrate_to_chat_id")


NOT_IN_CHAT = ("user not found", "participant_id_invalid", "member not found", "user_not_participant")


def in_group(chat, uid):
    """(member, seconds to trust the answer) from Telegram. A refusal counts as "not a member" only when
    Telegram says so about the user; any other error (wrong or migrated chat, outage) is unsure."""
    if chat > 0:
        return str(chat) == uid, MEMBER_TTL      # a private chat with the bot: only its own user
    for _ in range(2):
        try:
            m = telegram("getChatMember", {"chat_id": chat, "user_id": int(uid)}, timeout=5)
        except HTTPError as e:
            text, moved = refusal(e)
            if moved:
                chat = moved                     # the group became a supergroup: ask the new chat once
                continue
            print(f"Membership {chat} {uid}: HTTP {e.code} {text[:200]}", flush=True)
            if e.code == 400 and any(k in text.lower() for k in NOT_IN_CHAT):
                return False, OUTSIDER_TTL
            return False, UNSURE_TTL
        except Exception as e:
            print(f"Membership {chat} {uid}: {type(e).__name__}", flush=True)
            return False, UNSURE_TTL
        status = m.get("status")
        ok = status in ("creator", "administrator", "member") or (status == "restricted" and bool(m.get("is_member")))
        if not ok:
            print(f"Membership {chat} {uid}: status {status}", flush=True)
        return ok, MEMBER_TTL if ok else OUTSIDER_TTL
    return False, UNSURE_TTL


def member(key, uid):
    """Raises unless uid may use the room. Players who already played or have a wallet in this club always
    pass: the check is there to stop new accounts from taking the start money, not to lock out friends.
    Blocking on a cache miss: call it off the event loop."""
    now = time.time()
    with members_lock:
        hit = members.get((key, uid))
    if hit and hit[1] > now:
        require(hit[0], NOT_MEMBER)
        return
    with closing(connect()) as db:
        row = db.execute("SELECT chat FROM rooms WHERE key=?", (key,)).fetchone()
    if not row:
        return                                   # the handlers themselves say that the table was not found
    if row[0] < 0 and known(row[0], uid):
        ok, ttl = True, MEMBER_TTL
    else:
        ok, ttl = in_group(row[0], uid)
    with members_lock:
        if len(members) > 5000:
            members.clear()
        members[(key, uid)] = (ok, now + ttl)
    require(ok, NOT_MEMBER)


def auth(raw):
    """Signature and group membership. Can call Telegram, so on the event loop use await asyncio.to_thread(auth, raw)."""
    identity = signed(raw)
    member(identity[0], identity[1])
    return identity

def metrics(s,p,a,penalty,before,victim):
    stats=s.setdefault("metrics",{})
    for q,h in s["hands"].items():
        row=stats.setdefault(q,dict(peak=s.get("initial",7),draws=0,received=0,
            sent=0,passes=0,catches=0,misses=0,batch=0,r=0,b=0,g=0,y=0))
        row["peak"]=max(row["peak"],len(h))
    row=stats[p]
    if a["op"]=="catch":
        row["catches"]+=1
        stats[victim]["received"]+=2
    if a["op"]=="draw" and len(s["hands"][p])>before:
        row["draws"]+=1
        row["received"]+=int(bool(penalty))
    if a["op"]=="play" and len(s["hands"][p])<before:
        cards=a["cards"]
        row["batch"]=max(row["batch"],len(cards))
        row["passes"]+=int(bool(penalty))
        row["sent"]+=len(cards) if cards[0][1] in "DF" else 0
        row["misses"]+=int(s["pending"]==p)
        for card in cards:
            row[card[0] if card[0]!="w" else s["color"]]+=1


def ranks(db,chat):
    return {q:i for i,(q,) in enumerate(db.execute("SELECT uid FROM scores WHERE chat=? ORDER BY wins DESC,points DESC,name,uid",(chat,)),1)}


def finish_metrics(db,chat,s):
    data=s.get("metrics",{})
    if not data:return
    s["honors"]={}
    for k,title in zip(("sent","passes","catches","draws","peak","received","batch"),
        ("Главный душнила","Главная крыса","Детектив","Счастливчик","Магнат","Жертва вечера","Комбинатор")):
        best=(min if k=="draws" else max)(r[k] for r in data.values())
        if best or k=="draws":
            s["honors"][title]=dict(n=best,players=[p for p,r in data.items() if r[k]==best])
    for q,row in data.items():
        prev=db.execute("SELECT body FROM personal WHERE chat=? AND uid=?",(chat,q)).fetchone()
        total=json.loads(prev[0]) if prev else {}
        for k,v in row.items():
            total[k]=(max if k in ("peak","batch") else sum)([total.get(k,0),v])
        db.execute("INSERT OR REPLACE INTO personal VALUES(?,?,?)",(chat,q,json.dumps(total)))


def profile(db,chat,q):
    score=db.execute("SELECT name,wins,points FROM scores WHERE chat=? AND uid=?",(chat,q)).fetchone()
    require(score,"Профиль появится после входа за стол")
    rows=db.execute("""SELECT a.day,a.win,1+(SELECT COUNT(*) FROM rounds b WHERE b.chat=a.chat
        AND b.rev=a.rev AND b.points>a.points),a.points FROM rounds a WHERE a.chat=? AND a.uid=? ORDER BY a.rev""",(chat,q)).fetchall()
    best=run=0
    for _,w,_,_ in rows:
        run=run+1 if w else 0
        best=max(run,best)
    opponent=db.execute("""SELECT c.name,COUNT(*) FROM rounds a JOIN rounds b ON a.chat=b.chat AND a.rev=b.rev
        JOIN scores c ON c.chat=b.chat AND c.uid=b.uid WHERE a.chat=? AND a.uid=? AND b.points>a.points
        GROUP BY b.uid ORDER BY 2 DESC,c.name LIMIT 1""",(chat,q)).fetchone()
    peak=db.execute("SELECT n FROM peaks WHERE chat=? AND uid=?",(chat,q)).fetchone()
    old=db.execute("SELECT n FROM bigplays WHERE chat=? AND uid=?",(chat,q)).fetchone()
    stat=db.execute("SELECT body FROM personal WHERE chat=? AND uid=?",(chat,q)).fetchone()
    m=json.loads(stat[0]) if stat else {}
    favorite=max("rbgy",key=lambda k:m.get(k,0))
    n=len(rows)
    return dict(name=score[0],wins=score[1],points=score[2],games=n,rate=round(100*sum(r[1] for r in rows)/n,1) if n else None,
        average=round(sum(r[2] for r in rows)/n,2) if n else None,
        today=min((r[2] for r in rows if r[0]==today()),default=None),streak=best,
        last=sum(r[3]==0 for r in rows),opponent=opponent[0] if opponent else None,
        peakTitle=TITLES[min(6,peak[0] if peak else 0)],batch=old[0] if old else 0,
        favorite=favorite if m.get(favorite) else None,stats=m)


def record(db, chat, s):
    if s.get("tour"):
        # Турнир дня: a free match, scored by places; no regular win awards.
        s["tourPts"]=tourney.record(db,chat,"uno",s["rev"]+1,s["players"],tourney.uno_groups(s),s["names"])
    else:
        bank.finish(db,chat,s['names'],s['players'],s.get('winners') or s['places'][:1],'uno',s['rev']+1)
    entry = dict(award=s.get("award"),duration=s.get("duration"),moves=s.get("moves"),names=s["names"], places=s["places"], winners=s.get("winners", []),
                 moments=list(s.get("nominees",{}).values()), best=s.get("roundBest",{}), mode=s.get("mode","solo"))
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
            s["award"] = {"name":s["names"][loser],"player":loser,"losses":losses,"title":TITLES[losses]}
            lines.append(f'Новое звание · {s["names"][loser]} — {TITLES[losses]}')
    if s.get("award"):
        db.execute("UPDATE album SET body=json_set(body,'$.award',json(?)) WHERE chat=? AND rev=?",(json.dumps(s["award"]),chat,s["rev"]+1))
    if s.get("tour"):
        got=s.get("tourPts")
        lines.append("Турнир дня · "+(", ".join(f'{s["names"][q]} {n}' for q,n in sorted(got.items(),key=lambda x:-x[1])) if got else tourney.why_not(s["players"])))
    lines.extend(["", "Звания группы · "+s["day"], *rank_lines(db,chat)])
    if not club.quiet(db, chat, "uno"):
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
                    archive = db.execute("SELECT body FROM album WHERE chat=? AND rev=?",(chat,rev)).fetchone()
                    choices = json.loads(archive[0]).get("moments",[]) if archive else []
                    if db.execute("SELECT 1 FROM frames WHERE chat=? AND match=?",(chat,rev)).fetchone():
                        keyboard.append([{"text":"▶ Смотреть повтор","url":f"https://t.me/{username}?startapp={key}_film_{rev}"}])
                    if choices:
                        body += "\n\nМомент вечера · выберите эпизод"
                        for i,c in enumerate(choices):
                            body += f'\n{i+1}. {c["label"]}'
                            keyboard.append([{"text":f'{i+1} · {c["kind"]}',"callback_data":f"moment:{rev}:{i}"}])
                    for pos in range(0,len(body),3000):
                        msg={"chat_id":chat,"text":body[pos:pos+3000]}
                        if pos+3000>=len(body): msg["reply_markup"]={"inline_keyboard":keyboard}
                        telegram("sendMessage",msg)
                    db.execute("DELETE FROM results WHERE id=?", (rid,))
                    db.commit()
                    a=json.loads(archive[0]).get('award') if archive else None
                    if a and a.get('name'):
                        try:badge(chat,a)
                        except Exception as e:print("Award:",type(e).__name__,flush=True)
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
        snapshot(db,chat,new,"rematch",player)
        new["rev"] += 1
        db.execute("UPDATE rooms SET state=? WHERE chat=?", (json.dumps(new),chat))
    wake_views(key_for_chat(chat))
    return "Карты розданы! Нажмите «Открыть стол» под итогами."


def key_for_chat(chat):
    with closing(connect()) as db:
        return db.execute("SELECT key FROM rooms WHERE chat=?",(chat,)).fetchone()[0]


def vote(callback):
    chat=callback.get("message",{}).get("chat",{}).get("id")
    match=re.fullmatch(r"moment:(\d+):([0-2])",callback.get("data",""))
    if not match or chat is None:
        return "Голосование недоступно"
    rev,choice=map(int,match.groups())
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT body FROM album WHERE chat=? AND rev=?",(chat,rev)).fetchone()
        moments=json.loads(row[0]).get("moments",[]) if row else []
        if choice>=len(moments):
            return "Эпизод недоступен"
        db.execute("INSERT INTO moment_votes VALUES(?,?,?,?) ON CONFLICT(chat,rev,uid) DO UPDATE SET choice=excluded.choice",
                   (chat,rev,str(callback["from"]["id"]),choice))
    return "Голос учтён · результат в альбоме"


def nominate(s,kind,value,label,frames):
    nominees=s.setdefault("nominees",{})
    if value>nominees.get(kind,{}).get("value",0):
        nominees[kind]=dict(kind=kind,value=value,label=label,frames=frames)


def next_round(past, start):
    new = lobby()
    for k in ("players","names","mode","teams","skin","waiting","rev","initial","seconds","deputy","locked"):
        if k in past: new[k]=past[k]
    if start:
        deal(new)
        new["turnSince"]=time.time()
        new["tour"]=tourney.open_now() and len(new.get("players",()))>=tourney.MIN_PLAYERS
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
    host=manager(s,p)
    if op=="ready":
        require(old_phase=="lobby" and p in s["players"],"Сначала займите место")
        ready=s.setdefault("ready",[])
        if p in ready: ready.remove(p)
        else: ready.append(p)
        return
    if op=="configure":
        require(host and old_phase=="lobby","Только ведущий в лобби")
        key,value=a.get("field"),a.get("value")
        if key=="deputy":
            require(p==s["players"][0] and (value is None or value in s["players"][1:]),"Назначает создатель")
        elif key=="initial":
            require(type(value)==int and 3<=value<=10,"От 3 до 10 карт")
        elif key=="seconds":
            require(value in (30,60,90,120),"Выберите время")
        elif key=="locked":
            require(type(value)==bool,"Выберите режим входа")
        elif key=="reorder":
            seats=s["players"][1:]
            rng.shuffle(seats)
            s["players"][1:]=seats
            return
        else: raise ValueError("Нет такой настройки")
        s[key]=value
        return
    if op=="resume":
        require(host and old_phase=="game","Только ведущий")
        s.pop("paused",None)
        s.update(turnSince=time.time(),reminded=False)
        return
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
            if not s["players"]:s.pop("locked",None)
            s["names"].pop(p)
        else:
            target=a.get("target")
            require(s["players"][0]==p and target in s["players"] and target!=p,"Выберите нового ведущего")
            s["players"].remove(target)
            s["players"].insert(0,target)
        return
    if op=="pause":
        require(old_phase=="game" and host,"Пауза доступна ведущему")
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
        require(time.time()-s.get("turnSince",time.time())>=s.get("seconds",60) and not s.get("reminded"),"Напоминание уже отправлено или время ещё не вышло")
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
    if not paired(s):
        if cards:
            frame=dict(name=name,cards=cards,color=event["color"])
            nominate(s,"Сброс",len(cards),f'{name} · сброс {len(cards)} карт',[frame])
            if cards[0][1] in ("F","D"):
                path=(s.get("chainFrames",[]) if old_penalty else [])+[frame]
                s["chainFrames"]=path
                if len(path)>1:
                    nominate(s,"Перевод",len(path)," → ".join(f["name"] for f in path)+" · штраф +"+str(4 if cards[0][1]=="F" else 2),path)
        if op=="catch" and pending:
            label=name+" ловит "+s["names"][pending]+" · +2"
            nominate(s,"Поимка",1,label,[dict(name=label,cards=[],color=s.get("color"))])
    events=s.setdefault("events",[])
    events.append(event)
    s["events"]=events[-32:]
    if old_turn!=s.get("turn") or op in ("start","play") or (op=="draw" and old_penalty and not s.get("penalty")):
        s["turnSince"]=time.time()
        s["reminded"]=False

def public_uno_state(s,p):
    view = {k:v for k,v in s.items() if k not in ("analytics","caughtCount","transfers","metrics","nominees","chainFrames","hands","deck","pile","forced","pending","expelled","expelled_names","viewers","waiting")}
    view["events"]=[{k:v for k,v in e.items() if k not in ("drawn","slot") or e.get("p")==p} for e in s.get("events",[])]
    return view


def api(a):
    key, p, name, photo = auth(a["auth"])
    if a["op"]=="view" and a.get("wait") and isinstance(a.get("known"),int) and a.get("day")==today():
        wait_for_revision(key,a["known"])
    with closing(connect()) as db, db:
        if a["op"] not in ("view","album","profile","films","stats"):
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT chat,state FROM rooms WHERE key=?", (key,)).fetchone()
        require(row, "Стол не найден. Отправьте /uno в группе")
        chat, raw = row
        if a["op"]=="view" and economy.started(db,chat):
            economy.enter(db,chat,p,name,int(time.time()))
        s = json.loads(raw)
        if a["op"]=="films":return movies(db,chat,p,a.get("target"))
        if a["op"]=="stats":return analytics(db,chat,a.get("days",0))
        if a["op"]=="profile":
            q=str(a.get("target",p));data=profile(db,chat,q)
            more=db.execute("SELECT data FROM details WHERE chat=? AND uid=?",(chat,q)).fetchone()
            if more:
                m=json.loads(more[0]);rivals=m["rivals"]
                rival=db.execute("SELECT name FROM scores WHERE chat=? AND uid=?",(chat,max(rivals,key=rivals.get))).fetchone() if rivals else None
                data.update(seconds=m['time'],caught=m['caught'],card=max(m["cards"],key=m["cards"].get,default=None),rival=rival[0] if rival else None)
            return data
        if a["op"]=="album":
            entries=[]
            for rev,d,body in db.execute("SELECT rev,day,body FROM album WHERE chat=? ORDER BY rev DESC LIMIT 100",(chat,)):
                entry=dict(day=d,**json.loads(body))
                if entry.get("moments"):
                    totals=dict(db.execute("SELECT choice,count(*) FROM moment_votes WHERE chat=? AND rev=? GROUP BY choice",(chat,rev)))
                    for i,moment in enumerate(entry["moments"]): moment["votes"]=totals.get(i,0)
                entries.append(entry)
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
            before=len(s["hands"].get(p,[]))
            penalty=s.get("penalty",0)
            victim=s.get("pending")
            transition(s,p,name,a,db,chat)
            if s.get("deputy") not in s["players"][1:]: s.pop("deputy",None)
            if "ready" in s: s["ready"]=[q for q in s["ready"] if q in s["players"]]
            if was=="game" and not paired(s) and a["op"] in ("catch","draw","play"):
                metrics(s,p,a,penalty,before,victim)
            if paired(s): balance(s)
            for uid in s["players"]:
                db.execute("INSERT INTO scores VALUES(?,?,?,0,0,?,0) ON CONFLICT(chat,uid) DO UPDATE SET name=excluded.name WHERE name<>excluded.name",(chat,uid,s["names"][uid],day))
            if was!="game" and s["phase"]=="game":s["tour"]=tourney.open_now() and len(s["players"])>=tourney.MIN_PLAYERS
            if was!="done" or s["phase"]!="done":snapshot(db,chat,s,a["op"],p)
            if was!="done" and s["phase"]=="done":
                previous=ranks(db,chat)
                record(db,chat,s)
                if not paired(s):
                    finish_metrics(db,chat,s)
                    current=ranks(db,chat)
                    s["delta"]={q:previous[q]-current[q] for q in s["players"] if q in previous}
                queue_result(db,chat,key,s)
            s["rev"] = rev + 1
            db.execute("UPDATE rooms SET state=? WHERE key=?", (json.dumps(s),key))
        view = public_uno_state(s,p)
        if s["phase"]=="done":
            view["records"]=dict(db.execute("SELECT uid,n FROM bigplays WHERE chat=?",(chat,)))
            highlight=db.execute("SELECT play FROM highlights WHERE chat=? AND day=?",(chat,s.get("day",today()))).fetchone()
            if highlight: view["highlight"]=json.loads(highlight[0])
        pending = s["pending"]
        view["confirmEnd"] = pending_finish(s)
        if s["phase"] == "lobby" and manager(s,p):
            view["removedPlayers"] = [{"id": uid, "name": s.get("expelled_names", {}).get(uid, f"Игрок {uid}")}
                                      for uid in s.get("expelled", [])]
        view["excluded"] = p in s.get("expelled", [])
        view["deckSize"]=len(s.get("deck",[]))
        view["date"]=day
        view["tourOpen"]=tourney.open_now()
        if s["phase"]=="lobby":
            leaders=db.execute("SELECT a.name,sum(r.points) FROM rounds r JOIN scores a USING(chat,uid) WHERE r.chat=? AND r.day=? GROUP BY r.uid ORDER BY 2 DESC LIMIT 1",(chat,day)).fetchone()
            daily=db.execute("SELECT a.name FROM rounds r JOIN scores a USING(chat,uid) WHERE r.chat=? AND r.day=? AND r.win=1 ORDER BY r.rev DESC",(chat,day)).fetchall()
            view["evening"]=dict(n=len(daily),last=daily[0][0] if daily else None,leader=leaders[0] if leaders else None)
        view["champ"]=next((q for q, in db.execute("SELECT uid FROM scores WHERE chat=? AND wins>0 ORDER BY wins DESC,points DESC,name LIMIT 1",(chat,))),None)
        view["online"]=online(key)
        view["levels"]={q:min(6,n) for q,n in db.execute("SELECT uid,losses FROM scores WHERE chat=? AND day=?",(chat,day)) if q in s["players"]}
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
        view.update(equip=bank.persona(db,chat,p),me=p,hand=s["hands"].get(p,[]),counts={q:len(h) for q,h in s["hands"].items()},
                    top=s.get("pile",[None])[-1],forced=s.get("forced") if p==s.get("turn") else None,
                    scores=scores(db,chat))
        view.update(watching=p in s.get("viewers",{}),queued=p in s.get("waiting",{}),
                    previous=s.get("pile",[])[-3:-1],serverNow=time.time())
        view["titles"]={uid:TITLES[min(6,n)] for uid,n in db.execute("SELECT uid,losses FROM scores WHERE chat=? AND day=? AND losses>0",(chat,today())) if uid in s["players"]}
        view["titles"]={q:view["titles"].get(q,TITLES[0]) for q in s["players"]}
        if a["op"]!="view":
            db.commit()
            wake_views(key)
        if a["op"]=="remind":
            wake(chat,s["names"][s["turn"]])
        return view


channels={}


def online(key):
    with wait_lock:
        return list({uid for uid,_,_ in channels.get(key,())})


def broadcast(key,kind):
    with wait_lock:
        peers=list(channels.get(key,()))
    for _,loop,queue in peers:
        if not loop.is_closed():
            loop.call_soon_threadsafe(queue.put_nowait,kind)


async def stream(request):
    ws=web.WebSocketResponse(heartbeat=20,max_msg_size=32768)
    await ws.prepare(request)
    try:
        msg=await ws.receive(timeout=8)
        key,uid,_,_=await asyncio.to_thread(auth,msg.data)
    except (ValueError,TypeError,KeyError,AttributeError,asyncio.TimeoutError):
        await ws.close(code=1008)
        return ws
    queue=asyncio.Queue()
    peer=(uid,asyncio.get_running_loop(),queue)
    with wait_lock:channels.setdefault(key,set()).add(peer)
    async def publish():
        while True:
            kind=await queue.get()
            await ws.send_json(dict(kind=kind,online=online(key)))
    task=asyncio.create_task(publish())
    broadcast(key,"presence")
    try:
        async for message in ws:
            if message.type!=WSMsgType.TEXT:break
            try:
                data=None;data=json.loads(message.data)
                if data.get("kind")=="ping":
                    await ws.send_json({"kind":"pong","at":data.get("at")})
                    continue
                args=data["args"];args.update(auth=msg.data,wait=False)
                try:result=await asyncio.to_thread(api,args)
                except Exception:
                    telemetry.note("/api",dict(args),400)
                    raise
                telemetry.note("/api",dict(args))
                if not result.get("unchanged") and args["op"] not in ("profile","stats","films","album"):
                    if args.get("base")==getattr(ws,"prev_rev",None) and hasattr(ws,"prev_view"):
                        before=ws.prev_view
                        diff={k:v for k,v in result.items() if before.get(k)!=v or k not in before}
                        if args.get("deltaEvents") and "events" in diff and before.get("events"):
                            prev=before["events"]
                            tail=diff["events"]
                            incoming=[e for e in tail if e["id"]>ws.prev_rev]
                            if incoming and (prev+incoming)[-32:]==tail:
                                diff["_append"]=incoming
                                del diff["events"]
                        diff.update(_patch=True,_remove=list(before.keys()-result.keys()))
                    else:diff=result
                    ws.prev_rev=result["rev"];ws.prev_view=result
                    result=diff
                await ws.send_json(dict(kind="reply",id=data["id"],result=result),dumps=lambda o:json.dumps(o,ensure_ascii=False,separators=(",",":")))
            except Exception as e:
                await ws.send_json(dict(kind="reply",id=data.get("id") if isinstance(data,dict) else None,result=dict(error=str(e) if isinstance(e,ValueError) else "Проверьте ход")))
    finally:
        task.cancel()
        with wait_lock:
            channels[key].discard(peer)
            if not channels[key]:del channels[key]
        broadcast(key,"presence")
    return ws


async def post(request):
    try:
        args=await request.json()
        require(isinstance(args,dict),"Нужен объект")
        if args.get("op")=="view" and args.get("wait") and isinstance(args.get("known"),int) and args.get("day")==today():
            key,user,_,_=await asyncio.to_thread(auth,args.get("auth"))
            await await_revision(key,args["known"],user)
            args=dict(args,wait=False)
        result=await asyncio.to_thread(api,args)
        response=web.json_response(result,dumps=lambda v:json.dumps(v,ensure_ascii=False,separators=(",",":")))
        response.enable_compression()
        response.headers["Cache-Control"]="no-store"
        return response
    except (ValueError,TypeError,KeyError,IndexError) as e:
        return web.json_response({"error":str(e)},status=400)


CLUB = game_page("club.html").replace(b"__LOTS__",json.dumps(club.LOTS,ensure_ascii=False).encode())

@lru_cache(maxsize=2)
def compressed(page):
    return gzip.compress(page,compresslevel=6,mtime=0)

def send_page(request, page):
    headers={"Cache-Control":"no-store", "Vary":"Accept-Encoding","Referrer-Policy":"no-referrer"}
    if "gzip" in (x.strip().lower() for x in request.headers.get("Accept-Encoding","").split(",")):
        headers["Content-Encoding"]="gzip"
        page=compressed(page)
    return web.Response(body=page,content_type="text/html",charset="utf-8",headers=headers)

async def index(request):
    return send_page(request,HTML)

SPORT=game_page("sport.html")
STOCKS=game_page("stocks.html")
MARKETS=game_page("markets.html")
BUSINESS=game_page("business.html")
PANEL=game_page("admin.html", depth=False)
async def portal(request):
    if request.path=="/admin" or (request.path=="/" and request.query.get("tgWebAppStartParam","").endswith("_p28_admin")):
        return send_page(request,PANEL)
    if request.path=="/sport" or (request.path=="/" and request.query.get("tgWebAppStartParam","").endswith(("_p28_sport","_p28_sportlive"))):
        return send_page(request,SPORT)
    if request.path=="/stocks" or (request.path=="/" and request.query.get("tgWebAppStartParam","").endswith("_p28_stocks")):
        return send_page(request,STOCKS)
    if request.path=="/business" or (request.path=="/" and request.query.get("tgWebAppStartParam","").endswith("_p28_business")):
        return send_page(request,BUSINESS)
    if request.path=="/markets" or (request.path=="/" and request.query.get("tgWebAppStartParam","").endswith("_p28_markets")):
        return send_page(request,MARKETS)
    # Direct group and replay links can skip loading the club UI.
    query=request.query.get("tgWebAppStartParam","")
    direct=request.path=="/" and re.fullmatch(r"[a-zA-Z0-9_-]+",query) and not re.search(r"_p28_(home|city|durak|poker|nard|mafia|21|bag|duel_[0-9]+|season|casino|bank|exchange|transactions|missions|shop|card|rich|profile|settings|achievements|markets|stocks|business|admin)$",query)
    return send_page(request,HTML if direct else CLUB)

notices={}
async def clubpost(request):
    ev=None
    try:
        a=await request.json()
        require(type(a)==dict and type(a.get('auth'))==str,'Откройте /club в группе')
        identity=await asyncio.to_thread(auth,a['auth'])
        require(type(a.get('k'))==str and (a['k']=='home' or a['k'] in club.GAMES),'Неизвестный стол')
        room=identity[0],a['k']
        if a.get('wait') and a.get('op','view')=='view':
            ev=asyncio.Event()
            notices.setdefault(room,set()).add(ev)
        data=await asyncio.to_thread(club.transact,connect,lambda raw: identity,a)
        if ev and data.get('same'):
            try:
                await asyncio.wait_for(ev.wait(),17)
                data=await asyncio.to_thread(club.transact,connect,lambda raw: identity,a)
            except asyncio.TimeoutError:pass
        if a.get('op','view')!='view' or data.get('moved10'):
            for e in notices.get(room,()):e.set()
        r=web.json_response(data,dumps=lambda v:json.dumps(v,ensure_ascii=False,separators=(',',':')))
        r.enable_compression()
        r.headers['Cache-Control']='no-store'
        return r
    except (ValueError,TypeError,KeyError,IndexError,AttributeError) as e:
        return web.json_response({'error':str(e) if isinstance(e,ValueError) else 'Проверьте запрос'},status=400)
    finally:
        if ev:
            notices[room].discard(ev)
            if not notices[room]:notices.pop(room,None)

def panel_wake(chat,game):
    """After a reset from the admin panel, open views of that table reload at once."""
    try:
        key=key_for_chat(chat)
        if game=='uno':wake_views(key)
        for ev in notices.get((key,game),()):ev.set()
    except Exception:pass

def club_link(username,key,k,text):
    return {'text':text,'reply_markup':{'inline_keyboard':[[{'text':'Открыть админку' if k=='admin' else 'Открыть клуб' if k=='home' else 'Открыть футбол' if k.startswith('sport') else 'Открыть биржу' if k=='stocks' else 'Открыть прогнозы' if k=='markets' else 'Открыть бизнес' if k=='business' else 'Открыть казино' if k=='casino' else 'За стол','url':f'https://t.me/{username}?startapp={key}_p28_{k}'}]]}}

def duel_post(db,username,chat,key,k,text):
    """Снежная дуэль in the group: a challenge with «Принять» (deep link into the duel) and «Отказаться», or an edit of it."""
    m=re.match(r"^\[DUEL:(\d+)\]",text)
    if not m:return None
    did=int(m[1]);body=text[m.end():][:4050]
    row=db.execute('SELECT b,msg FROM season_duel WHERE id=?',(did,)).fetchone()
    if not row:return None
    if k=='duelx':
        if not row[1]:return None
        try:return telegram('editMessageText',dict(chat_id=chat,message_id=row[1],text=body))
        except HTTPError as e:
            if e.code!=400:raise
            return None
    keyboard=[[{'text':'Принять','url':f'https://t.me/{username}?startapp={key}_p28_duel_{did}'},
               {'text':'Отказаться' if row[0] else 'Отменить','callback_data':f'duel:no:{did}'}]]
    message=telegram('sendMessage',dict(chat_id=chat,text=body,reply_markup={'inline_keyboard':keyboard}))
    db.execute('UPDATE season_duel SET msg=? WHERE id=?',(message['message_id'],did))
    return message

def duel_callback(callback):
    """«Отказаться» / «Отменить» under a duel challenge in the group."""
    message=callback.get("message",{})
    chat=message.get("chat",{}).get("id")
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        answer=duel.callback(db,chat,str(callback["from"]["id"]),callback.get("data",""))
    return answer

def report10(db,username,chat,key,k,text):
    if k in ('duel','duelx'):
        return duel_post(db,username,chat,key,k,text)
    m=re.match(r"^\[P28:(\d+)\]",text) if k=='sport' else None
    if not m:
        return telegram('sendMessage',dict(chat_id=chat,**club_link(username,key,k,text[:4050])))
    i=int(m[1])
    row=db.execute('SELECT msg FROM sp_edit10 WHERE chat=? AND i=?',(chat,i)).fetchone()
    msg=dict(chat_id=chat,**club_link(username,key,k,text[m.end():][:4050]))
    if row:
        try:return telegram('editMessageText',dict(**msg,message_id=row[0]))
        except HTTPError as e:
            if e.code!=400:raise
            reason=e.read(2048).decode('utf-8','ignore').lower()
            if 'not modified' in reason:return
            if 'not found' not in reason and "can't be edited" not in reason:raise
    message=telegram('sendMessage',msg)
    db.execute('INSERT OR REPLACE INTO sp_edit10 VALUES(?,?,?)',(chat,i,message['message_id']))

def dm10():
    with closing(connect()) as db,db:
        row=db.execute('SELECT id,u,body FROM sp_dm10 ORDER BY id LIMIT 1').fetchone()
        if not row:return
        try:telegram('sendMessage',dict(chat_id=row[1],text=row[2][:4050]))
        except HTTPError as e:
            if e.code not in (400,403):raise
        db.execute('DELETE FROM sp_dm10 WHERE id=?',(row[0],))

def paper10(db,now):
    if os.getenv('P28_DAILY')!='1' or now.hour!=23:return
    day=now.date().isoformat()
    db.execute('CREATE TABLE IF NOT EXISTS paper10(chat INTEGER, day TEXT, PRIMARY KEY(chat,day))')
    start=int(now.replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
    for key,c in db.execute('SELECT key,chat FROM rooms WHERE chat NOT IN (SELECT chat FROM paper10 WHERE day=?)',(day,)).fetchall():
        q=db.execute('SELECT uid FROM club_players WHERE chat=? UNION SELECT uid FROM scores WHERE chat=? LIMIT 1',(c,c)).fetchone()
        msg=None
        if q:
            try:club.book(db,c,str(q[0]),dict(op='evening',key=key))
            except ValueError:pass
            else:msg=db.execute('SELECT last_insert_rowid()').fetchone()[0]
        top=db.execute('SELECT p.n,sum(pay-stake) FROM sp_slip s JOIN sp_people p ON p.c=s.c AND p.u=s.u WHERE s.c=? AND s.w>0 AND s.done>=? AND s.done<=? GROUP BY s.u ORDER BY 2 DESC LIMIT 3',(c,start,int(now.timestamp()))).fetchall()
        if top:
            add='⚽ Футбол · расчёты за день\n'+'\n'.join(n+' · '+sport.money(v) for n,v in top)
            if msg:db.execute("UPDATE club_messages SET text=substr(text||char(10)||char(10)||?,1,4050) WHERE id=?",(add,msg))
            else:db.execute("INSERT INTO club_messages(chat,game,room,text) VALUES(?,'home',?,?)",(c,key,add))
        if msg or top:db.execute('INSERT OR IGNORE INTO paper10 VALUES(?,?)',(c,day))
    db.execute("DELETE FROM paper10 WHERE day<date(?,'-31 day')",(day,))

def extras10():
    nxt=0;cup=0
    while True:
        try:
            if time.monotonic()>=cup:
                # Турнир дня: settle the evening at 23:00 and pay prizes from the club fund.
                cup=time.monotonic()+30
                with closing(connect()) as db,db:
                    db.execute('BEGIN IMMEDIATE')
                    tourney.tick(db)
                # Новогодний сезон: tree rewards, Happy hour cashback, burn warnings and the end of the season.
                with closing(connect()) as db,db:
                    db.execute('BEGIN IMMEDIATE')
                    season.tick(db)
        except Exception as e:
            print("Tournament or season:",type(e).__name__,flush=True)
        try:
            if time.monotonic()>=nxt:
                nxt=time.monotonic()+300
                with closing(connect()) as db,db:paper10(db,sport.datetime.now(sport.MSK))
            dm10()
        except Exception as e:
            print("Club digest:",type(e).__name__,flush=True)
            time.sleep(20)
        time.sleep(3)


def posts6(username):
    while True:
        try:
            with closing(connect()) as db,db:
                row=db.execute('SELECT id,chat,room,game,text FROM club_messages WHERE retry<=? ORDER BY id LIMIT 1',(time.time(),)).fetchone()
                if row:
                    rid,chat,key,k,text=row
                    db.execute('UPDATE club_messages SET retry=? WHERE id=?',(time.time()+60,rid));db.commit()
                    report10(db,username,chat,key,k,text)
                    if text.startswith('P28 Club · старт '):print('Club37 | start post sent',flush=True)
                    db.execute('DELETE FROM club_messages WHERE id=?',(rid,));db.commit()
                post_art(db)
        except Exception as exc:print('Club post:',type(exc).__name__,flush=True)
        time.sleep(3)

# Cached, deterministic city paintings. The phone downloads only the visible district.
from io import BytesIO
from PIL import Image,ImageDraw,ImageFont,ImageColor
import random

@lru_cache(maxsize=12)
def skyline(mid,hour):
    rng=random.Random(mid)
    t=list(club.CITIES).index(mid) if mid in club.CITIES else 0
    sky,midcol,pale,far,dark,ink,light=[
        ('#53355b','#fa8660','#ffe2a1','#9d5260','#552f46','#221e37','#fdb46b'),
        ('#191e55','#866eac','#ffc48e','#5b5489','#242650','#0e1936','#ffce7b'),
        ('#104066','#f3886b','#ffda98','#50668c','#253858','#0b223e','#ffcc7b'),
        ('#57539d','#f69a86','#ffe2b7','#9e5e78','#653650','#32213f','#f4bd7d'),
        ('#2562a2','#43b4ca','#ffdfab','#5a9da7','#176571','#0c344a','#ffe2a4')][t]
    if hour=='night':sky,midcol,pale,far='#080e25',('#47355f','#254791','#315887','#673e70','#214e78')[t],'#d38998','#303756'
    im=Image.new('RGB',(960,520),ink);d=ImageDraw.Draw(im)
    line=lambda a,c,w=1:d.line(a,c,width=w)
    box=lambda x,y,w,h,c:d.rectangle((x,y,x+w,y+h),c)
    disk=lambda x,y,r,c:d.ellipse((x-r,y-r,x+r,y+r),c)
    poly=lambda a,c:d.polygon(a,c)
    def mix(a,b,x):
        return tuple(round(u+(v-u)*x) for u,v in zip(ImageColor.getrgb(a),ImageColor.getrgb(b)))
    for y in range(350):
        line((0,y,960,y),mix(sky,midcol,y/195) if y<195 else mix(midcol,pale,(y-195)/155))
    sun=[603,260,631,615,327][t]
    for _ in range(85):disk(rng.randrange(960),rng.randrange(180),rng.random()*1.7,'#ffecce')
    disk(sun,189,49 if hour=='night' else 68,'#fff0c1')
    for _ in range(15):
        x=rng.randint(-130,950);y=rng.randint(80,270)
        poly((x,y,x+62,y-5,x+111,y-15,x+150,y-8,x+214,y),mix(sky if y<155 else midcol,pale,.35))
    if t==3:
        poly((0,275,166,200,290,105,347,92,389,97,463,175,587,222,697,141,821,239,960,300,960,355,0,355),'#886187')
        poly((155,211,290,105,347,92,389,97,470,180,411,147,377,113,402,165,329,109,263,178,288,133),'#ffe3ce')
        poly((631,190,697,141,742,176,694,156,682,174,681,161),'#ffe9cb')
    for x in range(0,960,14):
        y=rng.randrange(275,328)-(int(abs(x-480)*.2) if t==2 else 0)
        box(x,y,16,350-y,far)
        for z in range(y+4,336,9):
            if rng.randrange(3)==0:box(x+3,z,4,3,light)
    if t==0:
        for x,y in [(117,123),(267,59),(346,128),(788,138),(863,104)]:
            poly((x-14,320,x-8,y,x+8,y,x+14,320),dark);box(x,y,7,192,'#b85443');box(x-12,y,24,7,ink)
            for i in range(3):box(x-9,y+15+11*i,18,2,light)
        for x,y,w in [(0,215,215),(205,193,241),(399,251,189),(716,214,258)]:
            box(x,y,w,350-y,'#a74b43');box(x,y-6,w,7,ink)
            for a in range(x+6,x+w-16,25):
                box(a,y+2,3,343-y,'#ea814f')
                for r in range(y+12,320,36):
                    box(a+6,r,13,22,rng.choice([light,light,dark]));box(a+12,r,1,22,dark);box(a+6,r+7,13,1,dark)
        for x,y in [(176,156),(708,190)]:
            box(x-36,y,72,346-y,'#af5143');box(x+16,y,20,346-y,dark);poly((x-42,y,x,y-37,x+41,y),ink)
            disk(x-8,y+42,19,ink);disk(x-8,y+42,15,pale);line((x-8,y+30,x-8,y+42,x+1,y+45),ink,3)
    if t==1:
        for j,y in enumerate((185,129,67,134,41,108,159)):
            x=350+j*76
            poly((x-14,350,x,y+21,x+48,y,x+65,y+21,x+71,350),'#364978')
            poly((x+44,350,x+48,y,x+65,y+21,x+71,350),dark)
            for b in range(y+24,350,8):line((x,b,x+46,b-16),rng.choice([light,ink,'#7898cf']),3)
            line((x-9,350,x,y+21,x+48,y,x+44,350),pale,2)
            if j==4:box(x+36,16,2,31,light)
        import math
        for j in range(33):
            x=280+24*math.sin(j*.13-2);y=145+j*6
            line((x,y+6,x+72,y),pale if j%4==0 else '#4866ab',5)
    if t==2:
        for x,h in [(229,67),(713,102)]:
            for j in range(12):
                for direct in [-1,1]:line((x,h+10+j*4,x+direct*(45+18*j),280),'#ffdfaa',2)
            for direct in [-1,1]:
                poly((x,h,x+direct*9,h,x+direct*35,343,x+direct*11,343),ink)
                line((x+direct*4,h,x+direct*23,343),light,3)
            box(x-17,h+95,34,8,dark);disk(x,h,4,'#ffdfad')
        box(0,281,960,12,ink);box(0,279,960,2,light)
        for x in range(0,960,31):disk(x,274,3,light)
    if t==3:
        for x in (0,665):
            box(x,243,302,132,'#b95652');box(x,238,302,8,pale)
            for i in range(7):
                a=x+i*43+20;disk(a,282,13,ink);box(a-13,282,26,69,ink);box(a-6,295,12,48,light)
        box(0,347,960,172,dark)
        for j in range(12):
            x=423-19*j;y=202+28*j;box(x,y,960-2*x,28,'#e88d68');box(x,y,960-2*x,6,'#ffe5b1')
            for z in range(6):box(441,y+4*z,78,2,far)
            for v in [x,960-x]:box(v,y-24,4,26,ink);disk(v,y-25,10,ink)
    if t==4:
        for x,y,w in [(594,145,54),(661,118,63),(748,212,51)]:
            box(x,y,w,339-y,'#206086');box(x+w*.6,y,w*.4,340-y,'#f1bb92')
            for j in range(y,340,12):box(x-4,j,w+8,4,'#fff4d8')
    if t!=3:
        edge=302 if t==2 else 341
        for y in range(edge,520):line((0,y,960,y),mix(far if t!=4 or hour=='night' else '#24bfc8',ink,(y-edge)/(520-edge)))
        for _ in range(990):
            x=rng.randrange(960);y=rng.randrange(edge,519)
            box(x,y,rng.randrange(1,35),rng.choice([1,2]),light if abs(x-sun)<rng.randrange(50) else rng.choice([dark,far,ink]))
        if t<2:
            for x in range(-65,960,206):
                line([(x+i,340+int(35*((i-103)/103)**4)) for i in range(207)],ink,12)
                box(x,332,9,50,ink)
            box(0,332,960,7,ink);box(0,330,960,2,light)
            for x in range(10,960,55):box(x,311,2,22,ink);disk(x,310,4,pale)
        if t==2:
            poly((291,341,542,341,503,366,321,366),ink);box(326,315,38,26,'#ffeac9')
            for n in range(6):box(376+23*n,323,20,16,dark if n%2 else '#bd5d48')
        if t==4:
            for x,y,h in [(130,372,89),(414,347,139),(519,395,61),(725,362,99)]:
                poly((x-54,y,x+46,y,x+27,y+13,x-31,y+13),ink);box(x,y-h,3,h,ink)
                poly((x-4,y-h,x-4,y-8,x-45,y-8),'#fff3d4');poly((x+6,y-h*.8,x+42,y-8,x+6,y-8),'#ffbb77')
            import math
            for x,y,di in [(97,142,1),(858,125,-1),(789,217,1)]:
                line((x-di*34,480,x+di*7,y+20,x,y),ink,17)
                for i in range(10):
                    ang=i*.53-4.1
                    points=[(x+b*math.cos(ang)+a*math.sin(ang),y+b*math.sin(ang)-a*math.cos(ang)) for b,a in [(0,0),(55,32),(94,25),(123,1),(68,11)]]
                    poly(points,ink)
    for n in range(5):
        x=440+rng.randrange(120);y=78+rng.randrange(59);line((x-10,y-5,x,y,x+9,y-7),ink,3)
    return im

@lru_cache(maxsize=12)
def scenebytes(mid,hour):
    b=BytesIO();skyline(mid,hour).save(b,'WEBP',quality=86);return b.getvalue()

async def citypic(request):
    mid=request.match_info['mid'];hour=request.match_info['hour']
    if mid not in (*club.CITIES,'old') or hour not in ('day','night'):raise web.HTTPNotFound()
    return web.Response(body=await asyncio.to_thread(scenebytes,mid,hour),content_type="image/webp",headers={'Cache-Control':'public,max-age=604800,immutable'})

def postcard(m):
    img=Image.new('RGB',(960,810),'#0c1424');img.paste(skyline(m.get('mapid','old'),'day'),(0,0))
    d=ImageDraw.Draw(img);gold='#ffdb94'
    def txt(x,y,text,n,color=gold):
        while n>=13:
            f=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',n)
            if d.textlength(text,font=f)<910-x:break
            n-=1
        d.text((x,y),text,fill=color,font=f,anchor='lm')
    pal=['#ffc770','#6bcff9','#ee7f9a','#7fe5ae','#ba9df3','#ff9860']
    for i,q in enumerate(m['owners']):
        if q:
            h=13+14*m['build'][i];x=i*28+31;c=pal[m['ps'].index(q)]
            d.rectangle((x,510-h,x+24,514),fill=c)
            for j in range(510-h+4,507,9):d.line((x+5,j,x+18,j),fill='#16223b',width=4)
    txt(30,552,'P28   /   КВАРТАЛЫ     •     '+m['day'],20)
    txt(30,613,club.mapdata(m)['name'],51,'#fff6ed')
    txt(30,678,'Победа  ·  '+', '.join(m['names'][q] for q in m['winners']),30)
    for j,q in enumerate(m['ps']):
        x=30+(j%3)*309;y=734+j//3*39
        d.ellipse((x,y-8,x+16,y+8),fill=pal[j]);txt(x+24,y,m['names'][q][:13]+' · '+str(m['owners'].count(q)),18,'#d7e4f1')
    b=BytesIO();img.save(b,'PNG');return b.getvalue()

def post_art(db):
    row=db.execute("SELECT p.id,p.chat,a.body FROM club_postcards p JOIN club_archive a ON a.chat=p.chat AND a.game='city' AND a.rev=p.rev WHERE p.retry<=? LIMIT 1",(time.time(),)).fetchone()
    if not row:return
    pid,chat,body=row
    db.execute('UPDATE club_postcards SET retry=? WHERE id=?',(time.time()+300,pid));db.commit()
    boundary=secrets.token_hex(16)
    payload=(f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat}\r\n'
             f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="city.png"\r\nContent-Type: image/png\r\n\r\n').encode()+postcard(json.loads(body))+f'\r\n--{boundary}--\r\n'.encode()
    req=Request("https://api.telegram.org/bot"+TOKEN+"/sendPhoto",payload,{"Content-Type":"multipart/form-data; boundary="+boundary})
    with urlopen(req,timeout=30) as res:
        if json.load(res)['ok']:db.execute('DELETE FROM club_postcards WHERE id=?',(pid,))


# Read-only subscriptions. Mutations use revision-checked POSTs even when a socket drops.
async def table_stream(request):
    ws=web.WebSocketResponse(heartbeat=18,max_msg_size=32768)
    await ws.prepare(request)
    ev=asyncio.Event()
    route=None
    try:
        msg=await ws.receive_json(timeout=8)
        text=msg['auth'];k=msg['k']
        require(k in club.GAMES,'Стол недоступен')
        identity=await asyncio.to_thread(auth,text);route=(identity[0],k)
        notices.setdefault(route,set()).add(ev)
        prev=None
        async def watch():
            nonlocal prev
            args={'auth':text,'k':k,'op':'view'}
            due=None
            while not ws.closed:
                ev.clear()
                await asyncio.to_thread(auth,text)
                data=await asyncio.to_thread(club.transact,connect,lambda raw:identity,args)
                if data.get('moved10'):
                    for e in notices.get(route,()):e.set()
                if not data.get('same') and data!=prev:
                    # Wake up when the turn clock runs out, so the server can move for an idle player on time.
                    due=time.monotonic()+data['left10']+0.4 if data.get('left10') is not None else None
                    if prev is None:out={'full':data}
                    else:
                        out={'base':prev['rev'],'patch':{f:v for f,v in data.items() if f not in prev or v!=prev[f]},'remove':list(prev.keys()-data.keys())}
                    await ws.send_json(out,dumps=lambda v:json.dumps(v,ensure_ascii=False,separators=(',',':')))
                    prev=data
                    args.update(balance11=data.get('balance',0),online=data.get('online',[]),rev=data['rev'],day=data['day'],rx=(data.get('reaction') or [0,0,None])[2],expired=bool(data['ops'].get('expire') or data['ops'].get('clear')))
                wait=20 if due is None else max(0.3,min(20,due-time.monotonic()))
                try:await asyncio.wait_for(ev.wait(),wait)
                except asyncio.TimeoutError:
                    if due is None or time.monotonic()<due:await ws.send_json({'ping':True})
                    else:due=None
        async def closing_watch():
            try:await watch()
            except Exception:
                if not ws.closed:await ws.close(code=1011)
        task=asyncio.create_task(closing_watch())
        try:
            async for ignored in ws:break
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    except (ValueError,TypeError,KeyError,AttributeError,asyncio.TimeoutError):
        await ws.close(code=1008)
    finally:
        if route in notices:
            notices[route].discard(ev)
            if not notices[route]:notices.pop(route,None)
    return ws

def release_backup():
    if not Path(DB).is_file() or not Path(DB).stat().st_size:return
    dest=Path(DB).resolve().parent/'p28-backups'
    dest.mkdir(exist_ok=True)
    name=dest/'before-city-sport.sqlite'  # dedicated pre-migration snapshot, keep the wallet snapshot
    if name.exists():return
    temp=name.with_suffix('.tmp')
    with closing(connect()) as source,closing(sqlite3.connect(temp)) as copy:
        source.backup(copy,pages=128)
        if copy.execute("PRAGMA quick_check").fetchone()[0]!='ok':raise ValueError("SQLite check")
    temp.replace(name)
    print("CitySport | pre-migration backup verified",flush=True)


async def visual34(request):
    name = request.match_info['name']
    if name not in {'club-art-34.webp', 'latin.woff2', 'cyrillic.woff2', 'three160.js',
                    'three-LICENSE.txt', 'orbit45.js', 'city45.js', 'rooms45.js', 'tables46.js'}:
        raise web.HTTPNotFound()
    return web.FileResponse(Path(__file__).with_name("visual34") / name,
                            headers={"Cache-Control": "no-cache" if name.endswith(("45.js","46.js")) else "public, max-age=604800, immutable"})


def app():
    service=web.Application(client_max_size=32768,middlewares=[telemetry.middleware])
    service.router.add_get("/visual34/{name}", visual34)
    service.router.add_get("/live",stream)
    service.router.add_get("/club-live",table_stream)
    service.router.add_get("/city7/{mid}/{hour}.webp",citypic)
    service.router.add_post("/api",post)
    service.router.add_get("/",portal)
    service.router.add_get("/arena",index)
    service.router.add_get("/club",portal)
    service.router.add_get("/sport",portal)
    service.router.add_get("/markets",portal)
    service.router.add_get("/admin",portal)
    service.router.add_get("/stocks",portal)
    service.router.add_get("/business",portal)
    stocks.install(service,connect,auth)
    markets.install(service,connect,auth)
    business.install(service,connect,auth)
    panel.install(service,connect,auth,DB,
        backup=lambda u:threading.Thread(target=admin_backup,args=(u,),daemon=True).start(),
        wake=panel_wake)
    sport.install(service,connect,auth)
    service.router.add_post("/bank-api",bankpost)
    service.router.add_post("/table",clubpost)
    return service


def telegram(method, data, timeout=40):
    request = Request("https://api.telegram.org/bot"+TOKEN+"/"+method,json.dumps(data).encode(),{"Content-Type":"application/json"})
    try:
        with urlopen(request,timeout=timeout) as response:
            return json.load(response)["result"]
    except Exception as error:
        status = f"HTTP {error.code}" if isinstance(error, HTTPError) else type(error).__name__
        print(f"Telegram {method}: {status}", flush=True)
        raise


def send_file(chat, path, caption):
    """sendDocument with a multipart body (Bot API limit 50 MB)."""
    boundary = secrets.token_hex(16)
    head = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in (("chat_id", chat), ("caption", caption)))
    file_head = f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{Path(path).name}"\r\nContent-Type: application/gzip\r\n\r\n'
    body = head.encode() + file_head.encode() + Path(path).read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    request = Request("https://api.telegram.org/bot"+TOKEN+"/sendDocument", body, {"Content-Type": "multipart/form-data; boundary="+boundary})
    with urlopen(request, timeout=120) as response:
        return json.load(response)["result"]


backup_lock = threading.Lock()


def admin_backup(user, title="копия базы"):
    """Runs in its own thread: copy, check, compress and DM the database to admins. Returns the ids it reached."""
    users = [user] if isinstance(user, str) else list(user)
    path, sent = None, []
    try:
        with backup_lock:
            path, size = admin.snapshot(connect, Path(DB).resolve().parent / "p28-backups" / "admin")
            for u in users:
                try:
                    if path.stat().st_size > 49 * 2**20:
                        telegram("sendMessage", {"chat_id": u, "text": "Копия базы больше 50 МБ, Telegram её не примет."})
                    else:
                        send_file(u, path, f"P28 · {title} · {size // 1024} КБ без сжатия. Проверка SQLite пройдена.")
                    sent.append(u)
                    print("Admin backup sent", u, size, flush=True)
                except Exception as e:
                    print("Admin backup failed", u, type(e).__name__, e, flush=True)
                    try: telegram("sendMessage", {"chat_id": u, "text": "Не удалось отправить копию базы: " + type(e).__name__ + ". Сначала напишите боту в личку /start."})
                    except Exception: pass
    except Exception as e:
        print("Admin backup failed", type(e).__name__, e, flush=True)
        for u in users:
            try: telegram("sendMessage", {"chat_id": u, "text": "Не удалось сделать копию базы: " + type(e).__name__})
            except Exception: pass
    finally:
        if path:
            path.unlink(missing_ok=True)
    return sent


def weekly_backups():
    """Every Monday after BACKUP_HOUR (Moscow) DM every admin a compressed copy of the database.
    Who got which week is kept next to the database, so a restart neither repeats nor skips the week."""
    state_file = Path(DB).resolve().parent / "p28-backups" / "admin-weekly.json"
    while True:
        try:
            now = sport.datetime.now(sport.MSK)
            week = admin.week_of(now)
            try: state = json.loads(state_file.read_text())
            except (OSError, ValueError): state = {}
            due = admin.weekly_due(state, now, admin.backup_hour())
            if due:
                sent = admin_backup(due, "еженедельная копия базы · " + now.date().isoformat())
                for u in due:
                    admin.weekly_mark(state, week, u, u in sent)
                state_file.parent.mkdir(parents=True, exist_ok=True)
                tmp = state_file.with_suffix(".tmp")
                tmp.write_text(json.dumps(state))
                tmp.replace(state_file)
        except Exception as e:
            print("Weekly backup failed", type(e).__name__, e, flush=True)
        time.sleep(600)


ROUTES11={'casino':'casino','wallet':'bank','bank':'bank','exchange':'exchange','missions':'missions','card':'card','transactions':'transactions','shop':'shop','rich':'rich','profile':'profile','settings':'settings','achievements':'achievements'}
COMMANDS11={
'casino':'Казино · на ₽ из кошелька','club':'Открыть клуб','help':'Все команды','bank':'Кошелёк','wallet':'Кошелёк','exchange':'Кошелёк',
'card':'Карта клуба','missions':'Задания и награды','transactions':'История операций','shop':'Магазин и коллекция','rich':'Рейтинг капитала',
'uno':'Уно','durak':'Дурак','poker':'Покер','21':'21 очко','nard':'Нарды','city':'Кварталы','mafia':'Мафия',
'games':'Столы группы','online':'Участники за столами','profile':'Мой профиль','achievements':'Достижения','settings':'Внешний вид и графика',
'top':'Победы в клубе','week':'Итоги за 7 дней','month':'Итоги за 30 дней','eveningcard':'Карточка вечера','cityranks':'Звания в Кварталах',
'score':'Таблица Уно','today':'Уно сегодня','yesterday':'Уно вчера','ranks':'Звания в Уно','me':'Рекорды Уно','versus':'Ответь на сообщение соперника',
'sport':'Футбол','live':'Матчи в эфире','matches':'Расписание','balance':'Счета спорта','bets':'Мои купоны рейтинга','sportme':'Мой спортивный профиль',
'sporttop':'Прибыль за неделю','sportall':'Прибыль за всё время','sporthistory':'Архив рейтинга','sportstatus':'Состояние SStats',
'stocks':'Биржа · симулятор','markets':'Прогнозы · Polymarket и свои рынки','business':'Бизнес · город, холдинги и торги','start':'Меню группы','monopoly':'Кварталы','nardy':'Нарды'}
def register11():
    try:telegram('setMyCommands',dict(commands=[dict(command=k,description=v) for k,v in COMMANDS11.items()],scope=dict(type='all_group_chats')))
    except Exception:print('P28: group menu not updated',flush=True)

def extra11(db,chat,key,cmd,username):
    route=ROUTES11.get(cmd,'home')
    text='P28 · '+COMMANDS11[cmd]
    if cmd=='help':text+='\n'+'\n'.join('/'+k+'  '+v for k,v in COMMANDS11.items())
    if cmd=='rich':
        text+='\n'+'\n'.join(str(i)+'. '+r['n']+' · '+sport.money(r['value']) for i,r in enumerate(bank.wealth(db,chat)[:25],1))
    if cmd in ('week','month','top'):
        leaders=bank.leaders(db,chat,{'week':7,'month':30}.get(cmd,0))
        text+='\n'+'\n'.join(f'{i}. {n} · побед {wins} из {total}' for i,(n,wins,total) in enumerate(leaders,1)) if leaders else '\nПока нет партий'
    if cmd in ('games','online'):
        tables={g:json.loads(b) for g,b in db.execute('SELECT game,body FROM club_tables WHERE chat=?',(chat,))}
        tables['uno']=json.loads(db.execute('SELECT state FROM rooms WHERE chat=?',(chat,)).fetchone()[0])
        lines=[]
        for g,v in tables.items():
            ps=v.get('ps',v.get('players',[]))
            if not ps or v['phase']=='done':continue
            if cmd=='online':
                active=online(key) if g=='uno' else {u for u in ps if time.time()-club.presence9.get((chat,g,u),0)<43}
                ps=[q for q in ps if q in active]
            if ps:lines.append(bank.LABELS[g]+' · '+('Лобби' if v['phase']=='lobby' else 'Идёт игра')+' · '+', '.join(v['names'][q][:30] for q in ps))
        text+='\n'+('\n'.join(lines) or 'За столами пока никого')
    result=club_link(username,key,route,text)
    if route!='home':result['reply_markup']['inline_keyboard'][0][0]['text']=COMMANDS11[cmd]
    return result

async def bankpost(request):
    try:
        a=await request.json()
        require(type(a)==dict and isinstance(a.get('auth'),str),'Открой /bank в группе')
        d=await asyncio.to_thread(casino.transact if a.get("op")=="arcade" else bank.transact,connect,auth,a)
        if a.get('op') in ('buy','sell','equip','shop'):
            for g in club.GAMES:
                for ev in notices.get((signed(a['auth'])[0],g),()):ev.set()
        resp=web.json_response(d,headers={'Cache-Control':'no-store'})
        resp.enable_compression()
        return resp
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as e:
        return web.json_response({'error':str(e) if isinstance(e,ValueError) else 'Проверь данные'},status=400)


def duel_message(m,username):
    """Remember the sender's @nick for duel challenges; handle «/дуэль 5000» (or /duel). True when it was the command."""
    sender=m.get("from",{})
    text=m.get("text","") or ""
    is_cmd=text.lstrip().lower().startswith(("/дуэль","/duel"))
    if not sender.get("username") and not is_cmd:return False
    p=duel.parse(text) if is_cmd else None
    if p and p["bot"] and p["bot"].lower()!=username.lower():return True
    chat=m["chat"]["id"]
    reply=None
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        if sender.get("username") and not sender.get("is_bot"):duel.seen(db,chat,sender["id"],sender["username"])
        if p is None:return False
        if not db.execute("SELECT 1 FROM rooms WHERE chat=?",(chat,)).fetchone():
            reply="Сначала отправьте /club"
        else:
            reply=duel.command(db,chat,m)
    if reply:
        telegram("sendMessage",{"chat_id":chat,"text":reply,"reply_to_message_id":m.get("message_id")})
    return True


def poll():
    offset=0
    while True:
        try:
            username=telegram("getMe",{})["username"]
            print(f"Telegram connected: @{username}",flush=True)
            threading.Thread(target=register11,daemon=True).start()
            threading.Thread(target=posts6,args=(username,),daemon=True).start()
            threading.Thread(target=extras10,daemon=True).start()
            threading.Thread(target=publish_results,args=(username,),daemon=True).start()
            break
        except Exception:
            time.sleep(5)
    while True:
        try:
            for u in telegram("getUpdates",{"offset":offset,"timeout":25,"allowed_updates":["message","callback_query"]}):
                # Move past each update before handling it: one update that cannot be answered
                # (bot muted, chat migrated, Telegram error) must not stall every other group.
                offset=u["update_id"]+1
                try:
                    if "callback_query" in u:
                        cb = u["callback_query"]
                        data = cb.get("data","")
                        answer = vote(cb) if data.startswith("moment:") else duel_callback(cb) if data.startswith("duel:") else rematch(cb)
                        telegram("answerCallbackQuery", {"callback_query_id":cb["id"],"text":answer,"show_alert":True})
                        continue
                    m=u.get("message",{})
                    if m.get("chat",{}).get("type") in ("group","supergroup") and duel_message(m,username):
                        continue
                    match=re.match(r"^/(admin|casino|bank|card|shop|rich|transactions|missions|exchange|wallet|achievements|settings|profile|help|week|month|online|games|top|uno|score|club|durak|21|poker|nard|mafia|nardy|city|cityranks|monopoly|start|today|yesterday|me|versus|eveningcard|ranks|sport|live|matches|balance|bets|sporttop|sportme|sporthistory|sportall|sportstatus|stocks|markets)(?:@(\w+))?(?:\s|$)",m.get("text",""),re.I)
                    if match and (not match[2] or match[2].lower()==username.lower()):
                        chat=m["chat"]["id"]
                        msg={"chat_id":chat}
                        if match[1].lower()=="admin":
                            reply=m.get("reply_to_message",{}).get("from",{})
                            target=(str(reply["id"]),reply.get("first_name","Игрок")) if reply.get("id") and not reply.get("is_bot") else None
                            actor=str(m["from"]["id"])
                            if re.match(r"^\S+\s+panel\s*$",m.get("text",""),re.I) and actor in admin.admins() and m["chat"]["type"] in ("group","supergroup"):
                                with closing(connect()) as db, db:
                                    db.execute("INSERT OR IGNORE INTO rooms VALUES(?,?,?)",(secrets.token_urlsafe(20),chat,json.dumps(lobby())))
                                msg.update(club_link(username,key_for_chat(chat),"admin","Админка группы: игроки, столы, экономика, сервис.\nОткроется только у админов из ADMIN_IDS."))
                            elif re.match(r"^\S+\s+backup\s*$",m.get("text",""),re.I) and actor in admin.admins():
                                threading.Thread(target=admin_backup,args=(actor,),daemon=True).start()
                                msg["text"]="Готовлю копию базы. Пришлю файлом в личку через минуту."
                            elif m["chat"]["type"] in ("group","supergroup"):
                                msg["text"]=admin.run(connect,chat,str(m["from"]["id"]),m.get("text",""),target,lambda c=chat:wake_views(key_for_chat(c)),f'{chat}:{m.get("message_id")}')
                            else:
                                msg["text"]=f'Ваш Telegram id: {m["from"]["id"]}. Админ-команды работают в группе.'
                        elif m["chat"]["type"] not in ("group","supergroup"):
                            msg["text"]="Добавьте меня в группу и отправьте /club. Таблица группы — /score."
                        else:
                            with closing(connect()) as db, db:
                                db.execute("INSERT OR IGNORE INTO rooms VALUES(?,?,?)",(secrets.token_urlsafe(20),chat,json.dumps(lobby())))
                                key=db.execute("SELECT key FROM rooms WHERE chat=?",(chat,)).fetchone()[0]
                                cmd=match[1].lower()
                                k={"club":"home","start":"home","monopoly":"city","nardy":"nard"}.get(cmd,cmd)
                                if cmd in ROUTES11 or cmd in ('week','month','top','games','online','help'):
                                    msg.update(extra11(db,chat,key,cmd,username))
                                elif cmd=="stocks":
                                    msg.update(club_link(username,key,"stocks","P28 Инвестиции · акции РФ и США, облигации, фонды, валюта, крипта"))
                                elif cmd=="business":
                                    msg.update(club_link(username,key,"business",business.command(db,chat)))
                                elif cmd=="markets":
                                    msg.update(club_link(username,key,"markets",markets.command(db,chat)))
                                elif cmd in sport.COMMANDS:
                                    msg.update(club_link(username,key,"sportlive" if cmd=="live" else "sport",sport.command(db,chat,str(m["from"]["id"]),m["from"]["first_name"],cmd)))
                                elif k in club.GAMES or k=="home":
                                    msg.update(club_link(username,key,k,"ПАДОНКИ 2028 · "+("Игровой клуб" if k=="home" else club.GAMES[k][0])))
                                elif cmd=="cityranks":
                                    rows=club.standings(db,chat,"city")
                                    msg["text"]="Кварталы · звания за "+today()+"\n"+("\n".join(f"{r['name']} · {r['title']}  ({r['wins']}/{r['games']})" for r in rows) or "Ещё нет игроков. Отправьте /city")
                                elif match[1].lower()=="versus":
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
                except Exception as e:
                    print("Update failed",u.get("update_id"),type(e).__name__,str(e)[:200],flush=True)
        except Exception:
            time.sleep(3)


if __name__=="__main__":
    if not TOKEN:
        raise SystemExit("Задайте BOT_TOKEN в окружении сервера")
    if Path(DB).is_file() and Path(DB).stat().st_size:
        try:backup()
        except Exception as e:print("Backup failed",type(e).__name__,flush=True)
    release_backup()
    setup()
    economy_boot()
    season.boot(connect)   # the New Year season starts with the first boot of this code (once)
    print("CitySport | SQLite",DB,"| Volume",os.getenv("RAILWAY_VOLUME_MOUNT_PATH","not detected"),flush=True)
    threading.Thread(target=bank.rate_worker,args=(connect,),daemon=True).start()
    threading.Thread(target=backups,daemon=True).start()
    if DB!=":memory:":threading.Thread(target=weekly_backups,daemon=True).start()
    threading.Thread(target=markets.worker,args=(connect,),daemon=True).start()
    threading.Thread(target=business.worker,args=(connect,),daemon=True).start()
    threading.Thread(target=poll,daemon=True).start()
    telemetry.start(connect,signed)   # anonymous usage events, see telemetry.py
    web.run_app(app(),host="0.0.0.0",port=int(os.environ.get("PORT","8080")),access_log=None)


