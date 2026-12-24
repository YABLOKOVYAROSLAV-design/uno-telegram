"""Regression tests for P29; no production database or network."""
import ast
import pathlib
import unittest
import sqlite3
import json
from decimal import Decimal, ROUND_HALF_UP
import itertools
import math
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parent

def extract(path, name, env):
    tree = ast.parse((ROOT / path).read_text())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), path, "exec"), env)
    return env[name]

class Stability(unittest.TestCase):
    def test_syntax(self):
        for path in ROOT.glob("*.py"):
            ast.parse(path.read_text(), filename=str(path))

    def test_payout(self):
        payout = extract("sport.py", "payout", dict(itertools=itertools, math=math, Decimal=Decimal, ROUND_HALF_UP=ROUND_HALF_UP))
        self.assertEqual(payout(100, 2, [{"price":2,"r":1},{"price":3,"r":0}]), 200)
        self.assertEqual(payout(100, 2, [{"price":2,"r":1},{"price":3,"r":-1}]), 0)
        self.assertEqual(payout(100, 1, [{"price":2,"r":1},{"price":3,"r":-1}]), 100)

    def test_stale_cancellation(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("CREATE TABLE sp_slip(id,c,u,w,k,stake,legs,pay,done); CREATE TABLE sp_sent(c,w);")
        leg = dict(id=1,t=1000,mid=8250,price=2)
        db.execute("INSERT INTO sp_slip VALUES(1,1,1,1,1,100,?,NULL,NULL)", (json.dumps([leg]),))
        env = dict(json=json, feed=SimpleNamespace(events={1:dict(t=999,s="Cancelled")},regular={}), racing_ft=lambda *a:False, verified_leg=lambda *a:False, week=lambda t:1)
        extract("sport.py","same_fixture",env)
        extract("sport.py","store",env)
        settle = extract("sport.py","settle",env)
        self.assertEqual(settle(db,1100), {1:1000})
        self.assertIsNone(db.execute("SELECT pay FROM sp_slip").fetchone()[0])

    def test_backup_restore(self):
        import tempfile
        import time
        from contextlib import closing
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "game.sqlite"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE rooms(key TEXT, state TEXT)")
                db.execute("INSERT INTO rooms VALUES('room', 'active')")
            env = dict(DB=str(path), Path=pathlib.Path, today=lambda:"2026-12-19",
                       time=time, closing=closing, sqlite3=sqlite3,
                       connect=lambda:sqlite3.connect(path))
            backup = extract("server.py","backup",env)
            backup()
            saved=path.parent/"p28-backups"/"2026-12-19.sqlite"
            with closing(sqlite3.connect(saved)) as db:
                self.assertEqual(db.execute("SELECT state FROM rooms").fetchone()[0],"active")
                self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0],"ok")

    def test_duplicate_auth_fields(self):
        from urllib.parse import parse_qsl
        def require(ok, message):
            if not ok:
                raise ValueError(message)
        auth=extract("server.py","signed",dict(TOKEN="test-token",require=require,parse_qsl=parse_qsl))
        with self.assertRaises(ValueError):
            auth("hash=a&hash=b")
        with self.assertRaises(ValueError):
            auth("x"*16385)

    def test_wallet_overdraft_and_concurrent_debits(self):
        import tempfile
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing
        def need(ok, message):
            if not ok:
                raise ValueError(message)
        log=extract("bank.py","log",dict(need=need,provenance=lambda *a:None,week=lambda t:1))
        with tempfile.TemporaryDirectory() as directory:
            path=pathlib.Path(directory)/"wallet.sqlite"
            with closing(sqlite3.connect(path)) as db,db:
                db.executescript("CREATE TABLE b11_user(c,u,safe); CREATE TABLE b11_tx(c,u,t,w,kind,n,delta,label,nonce); INSERT INTO b11_user VALUES(1,'u',10000);")
            def debit(i):
                try:
                    with closing(sqlite3.connect(path,timeout=10)) as db,db:
                        db.execute("BEGIN IMMEDIATE")
                        log(db,1,'u',1,'purchase',8000,-8000,'test',str(i))
                    return True
                except ValueError:
                    return False
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sum(pool.map(debit,range(2))),1)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT safe FROM b11_user").fetchone()[0],2000)
                self.assertEqual(db.execute("SELECT count(*) FROM b11_tx").fetchone()[0],1)

    def test_coupon_refund_once(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("CREATE TABLE sp_slip(id,c,u,w,k,stake,legs,pay,done); CREATE TABLE sp_sent(c,w);")
        leg=dict(id=1,t=1000,mid=8250,price=2)
        db.execute("INSERT INTO sp_slip VALUES(1,1,1,1,1,100,?,NULL,NULL)",(json.dumps([leg]),))
        refunds=[]
        env=dict(json=json,feed=SimpleNamespace(events={1:dict(t=1000,s="Cancelled")},regular={}),racing_ft=lambda *a:False,verified_leg=lambda *a:False,week=lambda t:1,bank=SimpleNamespace(refund=lambda db,id,pay,t:refunds.append((id,pay))),payout=extract("sport.py","payout",dict(itertools=itertools,math=math,Decimal=Decimal,ROUND_HALF_UP=ROUND_HALF_UP)))
        extract("sport.py","same_fixture",env)
        extract("sport.py","store",env)
        settle=extract("sport.py","settle",env)
        settle(db,1100)
        settle(db,1101)
        self.assertEqual(refunds,[(1,100)])
        self.assertEqual(db.execute("SELECT pay FROM sp_slip").fetchone()[0],100)

    def test_active_uno_state_roundtrip(self):
        import game
        import tempfile
        from contextlib import closing
        from collections import Counter
        state=game.lobby()
        state.update(players=["1","2","3"],names={"1":"A","2":"B","3":"C"})
        game.deal(state)
        before=Counter(state["deck"]+state["pile"]+sum(state["hands"].values(),[]))
        with tempfile.TemporaryDirectory() as directory:
            path=pathlib.Path(directory)/"rooms.sqlite"
            with closing(sqlite3.connect(path)) as db,db:
                db.execute("CREATE TABLE rooms(key TEXT PRIMARY KEY,chat INTEGER UNIQUE,state TEXT NOT NULL)")
                db.execute("INSERT INTO rooms VALUES(?,?,?)",("room",1,json.dumps(state)))
            with closing(sqlite3.connect(path)) as db:
                restored=json.loads(db.execute("SELECT state FROM rooms WHERE key=?",("room",)).fetchone()[0])
            self.assertEqual(restored,state)
            game.draw(restored,restored["turn"])
            self.assertEqual(Counter(restored["deck"]+restored["pile"]+sum(restored["hands"].values(),[])),before)
            self.assertEqual(sum(before.values()),108)

    def test_public_uno_state_privacy(self):
        public=extract("server.py","public_uno_state",{})
        state=dict(phase="game",rev=4,hands={"1":["r1"],"2":["g2"]},deck=["b3"],pile=["y4"],forced="b3",pending="2",chainFrames=[{"hands":{"2":["g2"]}}],events=[{"p":"2","drawn":"g2","slot":0,"text":"draw"},{"p":"1","drawn":"r1","slot":1}])
        view=public(state,"1")
        for key in ("hands","deck","pile","forced","pending","chainFrames"):
            self.assertNotIn(key,view)
        self.assertNotIn("drawn",view["events"][0])
        self.assertNotIn("slot",view["events"][0])
        self.assertEqual(view["events"][1]["drawn"],"r1")
        self.assertEqual(state["events"][0]["drawn"],"g2")

if __name__ == "__main__":
    unittest.main()
