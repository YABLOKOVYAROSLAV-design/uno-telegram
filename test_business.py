"""P28 Business. Run with python -m unittest test_business."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest import TestCase, mock
import json
import sqlite3
import tempfile
import time

import bank
import business
import casino
import club
import sport
import stocks

C = -1001


class Business(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'x.sqlite'
        self.connect = lambda: sqlite3.connect(path)
        self.t = int(time.time())
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE rooms(key TEXT PRIMARY KEY, chat INTEGER UNIQUE, state TEXT NOT NULL)')
            db.execute("INSERT INTO rooms VALUES('k',?,'{}')", (C,))
            club.schema(db); sport.schema(db); bank.schema(db); stocks.schema(db); business.schema(db); casino.schema(db)
            for u, n in (('1', 'Аня'), ('2', 'Боря'), ('3', 'Гоша')):
                bank.ensure(db, C, u, n)
                bank.log(db, C, u, 0, 'award', 500_000, 500_000, 'test')
        stocks.INST.clear(); stocks.Q.clear()
        self.addCleanup(stocks.Q.clear); self.addCleanup(stocks.INST.clear)

    def act(self, u, op, t=None, **b):
        with closing(self.connect()) as db, db:
            return business.act(db, C, u, dict(b, op=op), t or self.t)

    def safe(self, u):
        with closing(self.connect()) as db:
            return bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', C, u)

    def biz(self, kind):
        with closing(self.connect()) as db:
            return business.live(db, C, kind)[0]

    def slip(self, u, legs, stake, pay, own=None, k=1, done=None):
        with closing(self.connect()) as db, db:
            sid = db.execute('INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs,pay,done) VALUES(?,?,?,?,?,?,?,?,?,?)',
                             (C, u, sport.week(self.t), self.t, str(time.time_ns()), k, stake, json.dumps(legs), pay, done or self.t + 5)).lastrowid
            if own is not None:
                db.execute('INSERT INTO fund12(id,own,gain,credit,contract) VALUES(?,?,0,0,"")', (sid, own))
            return sid

    def test_coffee_buy_days_and_collect(self):
        self.act('1', 'buy', kind='coffee')
        self.assertEqual(self.safe('1'), 430_000)
        self.assertRaises(ValueError, self.act, '1', 'buy', kind='coffee')
        with closing(self.connect()) as db:
            self.assertEqual(bank.fund_total(db, C), 70_000)
        b = self.biz('coffee')
        with mock.patch.object(business, 'randbelow', side_effect=lambda n: 50 if n == 100 else 800):
            v = self.act('1', 'view', t=self.t + 2 * 86400)
        b = self.biz('coffee')
        self.assertEqual(b['idle'], 2)
        self.assertGreater(b['kassa'], 0)
        before = self.safe('1')
        self.act('1', 'collect', id=b['id'], t=self.t + 2 * 86400)
        self.assertEqual(self.safe('1') - before, b['kassa'])
        self.assertEqual(self.biz('coffee')['kassa'], 0)

    def test_unattended_coffee_closes(self):
        self.act('1', 'buy', kind='coffee')
        with mock.patch.object(business, 'randbelow', side_effect=lambda n: 50 if n == 100 else 800):
            self.act('1', 'view', t=self.t + 5 * 86400)
        log = [x['label'] for x in self.act('1', 'view', t=self.t + 5 * 86400)['mine'][0]['log']]
        self.assertEqual(sum('закрыта' in x for x in log), 2)       # days 4 and 5

    def test_pool_buys_with_shares(self):
        self.act('1', 'pool', kind='book', n=200_000)
        self.assertEqual(self.safe('1'), 300_000)
        self.assertRaises(ValueError, self.act, '2', 'buy', kind='book')
        self.act('2', 'pledge', pool=1, n=200_000)                      # 150 000 needed, the rest stays
        self.assertEqual(self.safe('2'), 350_000)
        b = self.biz('book')
        with closing(self.connect()) as db:
            self.assertEqual(business.holders(db, b['id']), {'1': 5715, '2': 4285})
            self.assertEqual(bank.fund_total(db, C), 350_000)

    def test_pool_expires_and_refunds(self):
        self.act('1', 'pool', kind='slots', n=50_000)
        with closing(self.connect()) as db, db:
            business.expire(db, self.t + 73 * 3600)
        self.assertEqual(self.safe('1'), 500_000)

    def test_bookmaker_turnover_rules(self):
        self.act('1', 'buy', kind='book')
        leg = lambda i, p, r=1: dict(id=i, price=p, r=r, label='П1', t=0)
        a = self.slip('2', [leg(10, 2.0)], 10_000, 20_000, own=10_000)       # counts 10 000
        b = self.slip('2', [leg(11, 1.3, -1)], 10_000, 0, own=10_000)       # odds below 1.5
        c = self.slip('2', [leg(12, 2.5)], 20_000, 50_000, own=0)          # freebet: 70%
        d = self.slip('2', [leg(12, 1.6, -1)], 5_000, 0, own=5_000)        # same match, smaller: no
        e = self.slip('1', [leg(13, 3.0)], 50_000, 0, own=50_000)          # owner: no
        f = self.slip('3', [leg(14, 2.0, 0)], 7_000, 7_000, own=7_000)     # void: no
        g = self.slip('3', [leg(15, 1.3), leg(16, 1.3)], 10_000, 16_900, own=10_000, k=2)  # express 1.69: counts
        with closing(self.connect()) as db, db:
            business.football(db, self.t + 10)
            seen = dict(db.execute('SELECT slip,n FROM biz_seen'))
        self.assertEqual(seen, {a: 300, b: 0, c: 420, d: 0, e: 0, f: 0, g: 300})
        self.assertEqual(self.biz('book')['week_in'], 1020)

    def test_hedge_waits_for_the_other_single(self):
        self.act('1', 'buy', kind='book')
        leg = dict(id=20, price=2.0, r=1, label='П1', t=0)
        a = self.slip('2', [leg], 10_000, 20_000, own=10_000)
        self.slip('2', [dict(leg, label='П2', r=None)], 3_000, None, own=3_000)
        with closing(self.connect()) as db, db:
            business.football(db, self.t + 10)
            self.assertIsNone(db.execute('SELECT 1 FROM biz_seen WHERE slip=?', (a,)).fetchone())

    def test_weekly_cap(self):
        self.act('1', 'buy', kind='slots')
        with closing(self.connect()) as db, db:
            for _ in range(30):
                business.casino_round(db, C, '2', dict(mode='dice', stake=100_000, path=[1, 2]), self.t)
        self.assertEqual(self.biz('slots')['week_in'], 50_000)

    def test_casino_rounds(self):
        self.act('1', 'buy', kind='slots')
        with closing(self.connect()) as db, db:
            got = [business.casino_round(db, C, u, g, self.t) for u, g in [
                ('2', dict(mode='slots', stake=1000, path=[1, 1, 2])),
                ('2', dict(mode='flight', stake=1000, path=[0])),          # x1.2 at most: no
                ('2', dict(mode='flight', stake=1000, path=[0, 0, 0, 0])),  # x2.07: yes
                ('2', dict(mode='mine', stake=1000, path=[1, 2, 3])),      # x1.88: no
                ('1', dict(mode='dice', stake=1000, path=[1, 1]))]]         # owner
        self.assertEqual(got, [20, 0, 20, 0, 0])

    def test_casino_hook(self):
        self.act('1', 'buy', kind='slots')
        with closing(self.connect()) as db, db:
            bank.ensure(db, C, '2', 'Боря')
        auth = lambda raw: ('k', '2', 'Боря', None)
        rev = casino.transact(self.connect, auth, dict(auth='x'))['rev']
        casino.transact(self.connect, auth, dict(auth='x', action='slots', rules=21, arg=1000, rev=rev))
        self.assertEqual(self.biz('slots')['week_in'], 20)

    def test_daily_payout_and_costs(self):
        self.act('1', 'buy', kind='slots')
        with closing(self.connect()) as db, db:
            business.casino_round(db, C, '2', dict(mode='dice', stake=100_000, path=[1, 2]), self.t)
        before = self.safe('1')
        self.act('1', 'view', t=self.t + 86400)
        self.assertEqual(self.safe('1') - before, 2_000 - 430)

    def test_pawnshop(self):
        self.act('1', 'buy', kind='pawn')
        b = self.biz('pawn')
        self.assertEqual(b['kassa'], 200_000)
        with closing(self.connect()) as db:
            self.assertEqual(bank.fund_total(db, C), 50_000)
            self.assertEqual(business.capital(db, C, '1')[0], 35_000 + 200_000)
        self.assertRaises(ValueError, self.act, '2', 'borrow', n=10_000, days=7)    # no exchange account
        stocks.INST['SBER'] = dict(code='SBER', name='Сбер', cat='ru', cur='RUB', lot=1, kind='share', board='TQBR')
        stocks.publish('SBER', stocks.to_px(300), self.t - 60, stocks.to_px(300))
        with closing(self.connect()) as db, db:
            stocks.acct(db, C, '2')
            db.execute("INSERT INTO inv_pos VALUES(?,?,?,?,?,?)", (C, '2', 'SBER', 200, 6_000_000, self.t))
        self.assertEqual(self.act('2', 'view')['limit'], 30_000)
        self.act('2', 'borrow', n=30_000, days=7)
        self.assertEqual(self.safe('2'), 530_000)
        with closing(self.connect()) as db:
            self.assertEqual(business.capital(db, C, '2'), (0, 31_200))
            self.assertEqual(bank.state(db, C, '2', self.t)['debt'], 31_200)
            self.assertRaises(ValueError, bank.provenance, db, C, '2', 'save', '')
        # Overdue: the wallet is empty, so the exchange account pays.
        with closing(self.connect()) as db, db:
            bank.log(db, C, '2', self.t, 'award', 530_000, -530_000, 'test')
            business.tick(db, self.t + 8 * 86400)
            self.assertEqual(db.execute('SELECT status,paid FROM pawn_loan').fetchone(), ('paid', 31_200))
            self.assertEqual(stocks.positions(db, C, '2'), {})
            self.assertEqual(bank.first(db, 'SELECT rub FROM inv_acct WHERE u=?', '2'), 6_000_000 - 3_120_000)
        self.assertEqual(self.biz('pawn')['kassa'], 200_000 + 1_200 - 8 * 285)

    def test_offer_and_sale(self):
        self.act('1', 'buy', kind='coffee')
        bid = self.biz('coffee')['id']
        self.act('1', 'offer', id=bid, to='2', pct=40, price=30_000)
        oid = self.act('2', 'view')['offers'][0]['id']
        self.act('2', 'accept', offer=oid)
        with closing(self.connect()) as db:
            self.assertEqual(business.holders(db, bid), {'1': 6000, '2': 4000})
        self.assertEqual((self.safe('1'), self.safe('2')), (460_000, 470_000))
        self.assertRaises(ValueError, self.act, '2', 'sell', id=bid)
        self.act('1', 'sell', id=bid)
        self.assertEqual((self.safe('1'), self.safe('2')), (460_000 + 29_400, 470_000 + 19_600))

    def test_capital_and_tax(self):
        self.act('1', 'buy', kind='book')
        with closing(self.connect()) as db:
            self.assertEqual(bank.ingame(db, C, '1')['business'], 245_000)
            self.assertEqual(bank.taxable(db, C, '1'), 150_000 + 245_000)
            self.assertEqual(bank.state(db, C, '1', self.t)['capital'], 395_000)

    def test_share_board(self):
        bid = self.act('1','buy',kind='store')['mine'][0]['id']
        item = self.act('1','publish',id=bid,pct=100,price=80000)['listings'][0]
        self.assertRaises(ValueError,self.act,'1','accept',offer=item['id'])
        self.assertRaises(ValueError,self.act,'1','publish',id=bid,pct=1,price=100)
        self.assertRaises(ValueError,self.act,'3','decline',offer=item['id'])
        before = self.safe('1') + self.safe('2')
        result = self.act('2','accept',offer=item['id'])
        self.assertEqual(self.safe('1') + self.safe('2'),before)
        self.assertEqual(result['mine'][0]['mine'],100)
        self.assertEqual(result['listings'],[])
        self.assertRaises(ValueError,self.act,'3','accept',offer=item['id'])

    def test_new_industries(self):
        for kind in ['taxi','factory','store','office']:
            bid=self.act('1','buy',kind=kind)['club'][-1]['id']
            self.act('1','service',id=bid,kind='cover',on=True)
            self.act('1','manager',id=bid)
            self.assertRaises(ValueError,self.act,'2','service',id=bid,kind='ads',on=True)
            self.act('1','sell',id=bid)

    def test_service_daily_and_capital(self):
        bid=self.act('1','buy',kind='taxi')['mine'][0]['id']
        for k in ('ads','audit','cover'):
            self.act('1','service',id=bid,kind=k,on=True)
        with mock.patch.object(business,'randbelow',side_effect=[0,12]):
            b=self.act('1','view',t=self.t+86400)['mine'][0]
        self.assertEqual(b['week_cost'],2200*88//100+350+160+240)
        self.assertGreater(b['kassa'],0)
        with closing(self.connect()) as db,db:
            a=stocks.account(db,C,'1','Аня',{'op':'view'},self.t+86400)
            self.assertEqual(a['wealth'][-1][1],next(x['value'] for x in a['rich'] if x['id']=='1'))

    def test_public_issue_and_auction(self):
        bid=self.act('1','buy',kind='office')['mine'][0]['id']
        ipo=self.act('1','publish',mode='ipo',id=bid,pct=25,price=60000)['listings'][0]
        self.assertRaises(ValueError,self.act,'1','publish',mode='ipo',id=bid,pct=15,price=100)
        money=self.safe('1')
        r=self.act('2','accept',offer=ipo['id'])
        self.assertEqual(self.safe('1'),money)
        self.assertEqual(r['mine'][0]['kassa'],60000)
        self.assertEqual(r['mine'][0]['mine'],25)
        a=self.act('2','publish',mode='auction',id=bid,pct=10,price=10000)['listings'][0]
        later=self.t+28801
        self.assertRaises(ValueError,self.act,'3','accept',t=later,offer=a['id'],price=10000)
        result=self.act('3','accept',t=later,offer=a['id'],price=9500)
        self.assertEqual(result['mine'][0]['mine'],10)
        self.assertEqual(self.safe('3'),490500)

    def test_expired_and_unrelated(self):
        bid=self.act('1','buy',kind='store')['mine'][0]['id']
        item=self.act('1','publish',id=bid,pct=25,price=5000)['listings'][0]
        with closing(self.connect()) as db,db:
            self.assertRaises(ValueError,business.answer,db,C+1,'2',item['id'],True,self.t)
        self.assertRaises(ValueError,self.act,'2','accept',t=self.t+48*3600+1,offer=item['id'])

    def test_merge_and_rescue(self):
        dst=self.act('1','buy',kind='coffee')['mine'][0]['id']
        src=self.act('1','buy',kind='taxi')['mine'][1]['id']
        self.assertRaises(ValueError,self.act,'2','merge',id=dst,source=src)
        result=self.act('1','merge',id=dst,source=src)
        self.assertEqual(len(result['mine']),1)
        self.assertEqual(result['mine'][0]['level'],2)
        self.assertRaises(ValueError,self.act,'1','merge',id=dst,source=src)
        with closing(self.connect()) as db,db:
            db.execute('UPDATE biz SET kassa=-8000 WHERE id=?',(dst,))
        self.assertRaises(ValueError,self.act,'1','bankrupt',id=dst)
        self.assertEqual(self.act('1','recover',id=dst)['mine'][0]['kassa'],-6000)
        with closing(self.connect()) as db,db:
            db.execute('UPDATE biz SET kassa=-200000 WHERE id=?',(dst,))
        self.assertEqual(self.act('1','bankrupt',id=dst)['mine'],[])
