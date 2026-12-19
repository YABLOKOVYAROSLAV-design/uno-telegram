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
        settle = extract("sport.py","settle",env)
        self.assertEqual(settle(db,1100), {1:1000})
        self.assertIsNone(db.execute("SELECT pay FROM sp_slip").fetchone()[0])

if __name__ == "__main__":
    unittest.main()
