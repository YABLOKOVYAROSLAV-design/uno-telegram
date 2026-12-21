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
        self.assertEqual(b['safe'],31000)          # 30 000 prize + 1 000 daily bonus
        args=dict(deal=b['peers']['deals'][0]['id'],weekBill=b['vault']['weekBill'],nonce='accept-once-112')
        self.assertRaises(ValueError,self.request,'3','accept',20000,**args)
        for _ in range(2):
            self.assertEqual(self.request('2','accept',20000,**args)['safe'],21000)
        # Borrowed money is spent freely, but not lent on or put on deposit.
        self.assertEqual(self.request('2')['lendable'],0)
        self.assertRaises(ValueError,self.request,'2','offer',1000,bp=0,recipient='3')
        self.request('2','peerpay',4000,deal=args['deal'])
        self.clock.return_value=args['weekBill']
        for _ in range(2):
            borrower=self.request('2')
            # 17 050 still owed: the wallet pays 17 000, the last 50 is held back from the freebet.
            self.assertEqual(borrower['vault']['base'],99950)
            self.assertEqual(borrower['safe'],1000)    # the new day's bonus comes after the bill
            self.assertEqual(self.request('1')['safe'],11000+4000+17050+1000)

    def test_mixed_stake(self):
        t=self.clock.return_value
        w=bank.week(t)
        with closing(self.connect()) as db, db:
            bank.log(db,-1,'2',t,'earn',5000,5000,'Prior profit',w=w-bank.WEEK)
            sid=db.execute("""INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs)
                VALUES(-1,'2',?,?,'test',1,103000,'[]')""",(w,t)).lastrowid
            bank.fund(db,-1,'2',w,t,sid)
            self.assertEqual(bank.balance(db,-1,'2',w),2000)
            self.assertEqual(bank.ingame(db,-1,'2')['sport'],3000)
            db.execute("UPDATE sp_slip SET pay=stake WHERE id=?",(sid,))
            for _ in range(2):
                bank.refund(db,sid,103000,t)
        self.assertEqual(self.request('2')['safe'],6000)
        self.assertEqual(self.request('2')['balance'],106000)

    def test_both_loans(self):
        for uid,bank_first in [('2',True),('3',False)]:
            v=self.request(uid)['vault']
            bill=v['weekBill']
            def borrow():
                self.request(uid,'borrow',90000,bp=v['bp'],weekBill=bill)
            if bank_first:
                borrow()
            offer=self.request('1','offer',15000,bp=500,recipient=uid)
            self.request(uid,'accept',15000,deal=offer['peers']['deals'][0]['id'],weekBill=bill)
            if not bank_first:
                borrow()
            b=self.request(uid)
            self.assertEqual(b['safe'],106000)
            self.assertEqual(b['debt'],105000)
            self.assertTrue(b['peers']['blocked'])
            charge=b['vault']['loan']['charge']+15750
        # Player 3 spent everything: his debt is held back from the freebet, as before.
        with closing(self.connect()) as db, db:
            bank.log(db,-1,'3',self.clock.return_value,'award',106000,-106000,'spent')
        self.clock.return_value=bill
        two,three=self.request('2'),self.request('3')
        short=max(0,charge-106000)
        self.assertEqual((two['vault']['base'],two['safe']),(100000-short,max(0,106000-charge)+1000))
        self.assertEqual((three['vault']['base'],three['safe']),(0,1000))
        self.assertEqual(self.request('1')['safe'],1000+31500+1000)
        self.clock.return_value+=bank.WEEK
        self.assertEqual(self.request('3')['vault']['base'],200000-charge)
        self.assertEqual(self.request('2')['vault']['base'],100000)  # a small shortfall is cleared within one week

    def test_arcade(self):
        import casino
        with closing(self.connect()) as db,db:
            casino.schema(db)
        def play(action='view',arg=None,rev=None):
            return casino.transact(self.connect,lambda u: ('room',u,'Player',''),
                                   dict(auth='1',action=action,arg=arg,rev=rev,rules=21))
        self.assertEqual(play()['balance'],31000)   # wallet + daily bonus
        with patch('casino.randbelow',return_value=0):
            self.assertEqual(play('slots',100,0)['balance'],32640)
            self.assertRaises(ValueError,play,'slots',100,0)
            play('flight',100,1)
            self.assertEqual(play('route',2,2)['round']['pay'],300)
            self.assertEqual(play('take',None,3)['balance'],32840)
            play('mine',100,4)
        with patch('casino.randbelow',return_value=5):
            play('dig',2,5)
            self.assertRaises(ValueError,play,'dig',2,6)
            self.assertEqual(play()['round']['path'],[2])
        with patch('casino.randbelow',return_value=0):
            self.assertIsNone(play('dig',0,6)['round'])
        self.assertEqual(play()['balance'],32740)
        b=self.request('1')
        self.assertEqual(b['safe'],32740)
        self.assertTrue(any(x['label'].startswith('Казино · Слоты') for x in b['history']))
        self.assertRaises(ValueError,play,'slots',100000,9)

    def test_tower_removed(self):
        import casino,json
        with closing(self.connect()) as db,db:
            casino.schema(db)
        def play(action='view',arg=None,rev=None):
            return casino.transact(self.connect,lambda u: ('room',u,'Player',''),
                                   dict(auth='1',action=action,arg=arg,rev=rev,rules=21))
        start=play()
        self.assertRaises(ValueError,play,'tower',100,start['rev'])
        # A tower round left open before the update: two floors climbed, 216 on the table.
        with closing(self.connect()) as db,db:
            bank.log(db,-1,'1',self.clock.return_value,'casino',100,-100,'Казино · Башня · ставка')
            body=dict(round=dict(mode='tower',stake=100,path=[0,1],pay=216),history=[])
            db.execute('INSERT OR REPLACE INTO arcade13 VALUES(-1,?,?,0,?,?)',('1',bank.day(self.clock.return_value),start['rev'],json.dumps(body)))
        s=play('climb',0,start['rev'])
        self.assertIsNone(s['round'])
        self.assertEqual(s['balance'],start['balance']-100+216)
        self.assertEqual(play()['balance'],start['balance']+116)
        self.assertTrue(any(x['label']=='Казино · Башня · игра закрыта, возврат' for x in self.request('1')['history']))

    def test_daily_bonus_once(self):
        self.assertEqual(self.request('2')['safe'],1000)
        self.assertEqual(self.request('2')['safe'],1000)
        self.clock.return_value+=bank.DAY
        self.assertEqual(self.request('2')['safe'],2000)

    def test_tables_play_on_wallet(self):
        self.request('2')
        with closing(self.connect()) as db, db:
            club.account(db,-1,'poker','2','Player 2')
            club.transfer(db,-1,'poker','2',-500)
            self.assertEqual(club.wallet(db,-1,'poker','1')[0],30000)
            self.assertRaises(ValueError,club.transfer,db,-1,'poker','3',-500)
        with closing(self.connect()) as db:
            self.assertEqual(db.execute("SELECT label,delta FROM b11_tx WHERE u='2' AND kind='table'").fetchall(),[('Покер · взнос',-500)])


class Migration(TestCase):
    def test_chips_move_into_wallet(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        connect = lambda: sqlite3.connect(Path(tmp.name) / "m.sqlite")
        with closing(connect()) as db, db:
            club.schema(db); sport.schema(db); bank.schema(db)
            db.execute('DELETE FROM migrated12 WHERE version=13')
            rows = [('poker', 'v', 17210, 9), ('21', 'v', 7000, 54), ('durak', 'v', 10000, 0), ('poker', 'a', 19370, 12), ('durak', 'k', 9900, 0)]
            for g, u, bal, games in rows:
                db.execute('INSERT INTO club_players(chat,game,uid,name,balance,games) VALUES(-1,?,?,?,?,?)', (g, u, 'N' + u, bal, games))
            db.execute("INSERT INTO b11_assets VALUES(-1,'v','poker',9440)")
            bank.ensure(db, -1, 'v', 'Nv')
            bank.log(db, -1, 'v', 0, 'award', 5000, 5000, 'old')
        for _ in range(2):  # the move happens once
            with closing(connect()) as db, db:
                bank.schema(db)
        with closing(connect()) as db:
            safe = dict(db.execute('SELECT u,safe FROM b11_user WHERE c=-1'))
            self.assertEqual(safe, {'v': 95290, 'a': 19370, 'k': 9900})
            self.assertEqual(db.execute('SELECT sum(balance) FROM club_players').fetchone()[0], 0)
            labels = [x for x, in db.execute("SELECT label FROM b11_tx WHERE kind='merge' AND u='v' ORDER BY id")]
            self.assertEqual(labels, ['Перенос: Фишки 17 210 → 83 290 ₽', 'Перенос: Жетоны 7 000 → 7 000 ₽'])
