"""Regression tests for the group wallet. Run with python -m unittest test_wallet."""
from contextlib import closing
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import secrets
import sqlite3
import tempfile

import bank
import club
import sport


class Wallet(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.connect = lambda: sqlite3.connect(Path(tmp.name) / "wallet.sqlite")
        clock = patch("time.time", return_value=bank.midnight("2026-12-16"))
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        with closing(self.connect()) as db, db:
            club.schema(db)
            sport.schema(db)
            bank.schema(db)
            db.execute("CREATE TABLE rooms(key TEXT,chat INTEGER)")
            db.execute("INSERT INTO rooms VALUES('room',-1)")
            for uid in ('1','2','3'):
                bank.ensure(db,-1,uid,'Player '+uid)
            bank.log(db,-1,'1',self.clock.return_value,'award',30000,30000,'Prize')

    def request(self, uid, op='view', n=0, **extra):
        payload = dict(auth=uid, op=op, n=n, week=bank.week(self.clock.return_value))
        payload.update(extra)
        payload.setdefault('nonce',secrets.token_hex(16))
        return bank.transact(self.connect,lambda u: ('room',u,'Player '+u,''),payload)

    def test_credit(self):
        self.assertRaises(ValueError,self.request,'1','buy',1,game='poker')
        b=self.request('1','offer',20000,bp=525,recipient='2')
        self.assertEqual(b['safe'],30000)
        args=dict(deal=b['peers']['deals'][0]['id'],weekBill=b['vault']['weekBill'],nonce='accept-once-112')
        self.assertRaises(ValueError,self.request,'3','accept',20000,**args)
        for _ in range(2):
            self.assertEqual(self.request('2','accept',20000,**args)['available'],20000)
        self.request('2','buy',500,game='poker')
        self.assertEqual(self.request('2','sell',500,game='poker')['available'],15000)
        self.request('2','peerpay',4000,deal=args['deal'])
        self.clock.return_value=args['weekBill']
        for _ in range(2):
            borrower=self.request('2')
            self.assertEqual(borrower['vault']['base'],82950)
            self.assertEqual(borrower['available'],0)
            self.assertEqual(self.request('1')['safe'],31050)

    def test_mixed_stake(self):
        t=self.clock.return_value
        w=bank.week(t)
        with closing(self.connect()) as db, db:
            bank.log(db,-1,'2',t,'earn',5000,5000,'Prior profit',w=w-bank.WEEK)
            sid=db.execute("""INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs)
                VALUES(-1,'2',?,?,'test',1,103000,'[]')""",(w,t)).lastrowid
            bank.fund(db,-1,'2',w,t,sid)
            self.assertEqual(bank.balance(db,-1,'2',w),2000)
            db.execute("UPDATE sp_slip SET pay=stake WHERE id=?",(sid,))
            for _ in range(2):
                bank.refund(db,sid,103000,t)
        self.assertEqual(self.request('2')['available'],5000)
        self.assertEqual(self.request('2')['balance'],105000)
