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


class Fixture(TestCase):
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


class Business(Fixture):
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


class Upgrades(Fixture):
    """Upgrades of a shared business need every holder's consent; each pays their own part."""

    COST = 30_000     # store, level 1 -> 2, before the new economy

    def store(self, *shares):
        """A store owned by '1', then shares passed on as (buyer, pct) through offer and accept."""
        bid = self.act('1', 'buy', kind='store')['mine'][0]['id']
        for buyer, pct in shares:
            self.share(bid, '1', buyer, pct)
        return bid

    def share(self, bid, seller, buyer, pct, t=None):
        self.act(seller, 'offer', id=bid, to=buyer, pct=pct, price=0, t=t)
        oid = next(o['id'] for o in self.act(buyer, 'view', t=t)['offers'] if o['biz'] == bid)
        self.act(buyer, 'accept', offer=oid, t=t)

    def card(self, u, bid, t=None):
        return next(b for b in self.act(u, 'view', t=t)['mine'] if b['id'] == bid)

    def level(self, bid):
        with closing(self.connect()) as db:
            return business.row(db, bid)['level']

    def fund(self):
        with closing(self.connect()) as db:
            return bank.fund_total(db, C)

    def status(self, pid):
        with closing(self.connect()) as db:
            return bank.first(db, 'SELECT status FROM biz_upgrade WHERE id=?', pid)

    def set_safe(self, u, n):
        with closing(self.connect()) as db, db:
            db.execute('UPDATE b11_user SET safe=? WHERE c=? AND u=?', (n, C, u))

    def propose(self, u, bid, t=None):
        self.act(u, 'upgrade', id=bid, t=t)
        return self.card(u, bid, t)['upgrade']['id']

    def wallets(self, *us):
        return tuple(self.safe(u) for u in us)

    def test_sole_owner_upgrades_at_once(self):
        bid = self.store()
        before, fund = self.safe('1'), self.fund()
        self.act('1', 'upgrade', id=bid)
        self.assertEqual(self.level(bid), 2)
        self.assertEqual(before - self.safe('1'), self.COST)
        self.assertEqual(self.fund() - fund, self.COST)
        with closing(self.connect()) as db:
            self.assertEqual(bank.first(db, 'SELECT count(*) FROM biz_upgrade'), 0)
        self.assertIsNone(self.card('1', bid)['upgrade'])

    def test_non_holder_cannot_upgrade_or_answer(self):
        bid = self.store(('2', 50))
        self.assertRaises(ValueError, self.act, '3', 'upgrade', id=bid)
        pid = self.propose('2', bid)
        self.assertRaises(ValueError, self.act, '3', 'upgrade_yes', id=bid, proposal=pid)
        self.assertRaises(ValueError, self.act, '3', 'upgrade_no', id=bid, proposal=pid)
        self.assertEqual(self.status(pid), 'open')

    def test_partner_proposes_major_agrees(self):
        bid = self.store(('2', 40))                 # 60/40, '1' is the major holder
        start, fund = self.wallets('1', '2'), self.fund()
        msg = self.act('2', 'upgrade', id=bid)['note']
        self.assertIn('совладельцам', msg)
        self.assertEqual(self.wallets('1', '2'), start)          # nothing charged yet
        self.assertEqual(self.level(bid), 1)
        self.assertEqual(self.fund(), fund)
        pid = self.card('2', bid)['upgrade']['id']
        r = self.act('1', 'upgrade_yes', id=bid, proposal=pid)
        self.assertIn('Все согласны', r['note'])
        self.assertEqual(self.level(bid), 2)
        self.assertEqual(start[0] - self.safe('1'), 18_000)
        self.assertEqual(start[1] - self.safe('2'), 12_000)
        self.assertEqual(self.fund() - fund, self.COST)
        self.assertEqual(self.status(pid), 'done')
        c = self.card('1', bid)
        self.assertIsNone(c['upgrade'])
        self.assertEqual(c['level'], 2)
        with closing(self.connect()) as db:
            self.assertEqual(business.row(db, bid)['invested'], 105_000 + self.COST)
            labels = [l for l, in db.execute('SELECT label FROM biz_log WHERE biz=? ORDER BY id', (bid,))]
        self.assertTrue(any('согласились все' in l for l in labels))

    def test_fifty_fifty_major_proposes(self):
        bid = self.store(('2', 50))
        start = self.wallets('1', '2')
        pid = self.propose('1', bid)
        self.act('2', 'upgrade_yes', id=bid, proposal=pid)
        self.assertEqual(self.level(bid), 2)
        self.assertEqual((start[0] - self.safe('1'), start[1] - self.safe('2')), (15_000, 15_000))

    def test_refusals(self):
        bid = self.store(('2', 50))
        pid = self.propose('2', bid)
        self.assertRaises(ValueError, self.act, '2', 'upgrade', id=bid)       # already proposed
        self.assertRaises(ValueError, self.act, '1', 'upgrade', id=bid)       # by anyone
        self.assertRaises(ValueError, self.act, '2', 'upgrade_yes', id=bid, proposal=pid)   # proposer agreed already
        self.assertRaises(ValueError, self.act, '1', 'upgrade_yes', id=bid, proposal=pid + 1)
        self.assertRaises(ValueError, self.act, '1', 'upgrade_yes', id=bid, proposal=None)
        self.assertRaises(ValueError, self.act, '1', 'upgrade_yes', id=bid + 1, proposal=pid)
        self.assertEqual(self.level(bid), 1)
        self.assertEqual(self.status(pid), 'open')

    def test_agreeing_twice_refused(self):
        bid = self.store(('2', 40), ('3', 30))       # 30/40/30
        pid = self.propose('1', bid)
        self.act('2', 'upgrade_yes', id=bid, proposal=pid)
        self.assertRaises(ValueError, self.act, '2', 'upgrade_yes', id=bid, proposal=pid)
        self.assertEqual(self.level(bid), 1)

    def test_decline_closes_without_charge(self):
        bid = self.store(('2', 50))
        start = self.wallets('1', '2')
        pid = self.propose('2', bid)
        self.act('1', 'upgrade_no', id=bid, proposal=pid)
        self.assertEqual(self.status(pid), 'declined')
        self.assertEqual(self.wallets('1', '2'), start)
        self.assertEqual(self.level(bid), 1)
        self.assertIsNone(self.card('2', bid)['upgrade'])
        self.assertRaises(ValueError, self.act, '1', 'upgrade_yes', id=bid, proposal=pid)
        with closing(self.connect()) as db:
            dms = [b for b, in db.execute("SELECT body FROM sp_dm10 WHERE u='2' ORDER BY id")]
        self.assertTrue(any('отклонил' in b for b in dms))
        pid2 = self.propose('1', bid)                  # a new one is possible
        self.assertNotEqual(pid2, pid)
        self.act('2', 'upgrade_yes', id=bid, proposal=pid2)
        self.assertEqual(self.level(bid), 2)

    def test_proposer_cancels(self):
        bid = self.store(('2', 50))
        start = self.wallets('1', '2')
        pid = self.propose('2', bid)
        self.assertEqual(self.act('2', 'upgrade_no', id=bid, proposal=pid)['note'], 'Предложение отменено')
        self.assertEqual(self.status(pid), 'cancel')
        self.assertEqual(self.wallets('1', '2'), start)
        self.assertRaises(ValueError, self.act, '1', 'upgrade_yes', id=bid, proposal=pid)
        pid2 = self.propose('2', bid)
        self.assertEqual(self.status(pid2), 'open')

    def test_expires_lazily(self):
        bid = self.store(('2', 50))
        pid = self.propose('2', bid)
        late = self.t + business.UPGRADE_HOURS * 3600
        self.assertEqual(self.card('1', bid, late)['upgrade']['id'], pid)    # still on time at exactly 24h
        self.assertEqual(self.card('1', bid, late)['upgrade']['expires'], late)
        self.assertRaises(ValueError, self.act, '1', 'upgrade_yes', id=bid, proposal=pid, t=late + 1)
        self.assertEqual(self.status(pid), 'open')        # the refusal rolled back with its transaction
        self.assertIsNone(self.card('1', bid, late + 1)['upgrade'])
        self.assertEqual(self.status(pid), 'expired')
        self.assertEqual(self.level(bid), 1)
        self.assertEqual(self.propose('1', bid, late + 1), pid + 1)

    def test_expires_in_worker(self):
        bid = self.store(('2', 50))
        pid = self.propose('2', bid)
        with closing(self.connect()) as db, db:
            business.expire(db, self.t + business.UPGRADE_HOURS * 3600)
        self.assertEqual(self.status(pid), 'open')
        with closing(self.connect()) as db, db:
            business.expire(db, self.t + business.UPGRADE_HOURS * 3600 + 1)
        self.assertEqual(self.status(pid), 'expired')

    def test_share_change_between_holders_makes_it_stale(self):
        bid = self.store(('2', 50))
        pid = self.propose('2', bid)
        self.share(bid, '1', '2', 10)                  # now 40/60
        self.assertEqual(self.status(pid), 'stale')
        self.assertRaises(ValueError, self.act, '1', 'upgrade_yes', id=bid, proposal=pid)
        self.assertEqual(self.level(bid), 1)
        self.assertIsNone(self.card('1', bid)['upgrade'])

    def test_share_to_newcomer_makes_it_stale(self):
        bid = self.store(('2', 50))
        start = self.wallets('1', '2')
        pid = self.propose('1', bid)
        self.share(bid, '2', '3', 20)
        self.assertRaises(ValueError, self.act, '2', 'upgrade_yes', id=bid, proposal=pid)
        self.assertEqual(self.status(pid), 'stale')
        self.assertEqual(self.wallets('1', '2'), start)
        # A new proposal goes to all three holders.
        pid2 = self.propose('3', bid)
        self.assertEqual(self.card('3', bid)['upgrade']['waiting'], ['Аня', 'Боря'])

    def test_stale_on_shares_changed_outside_answer(self):
        bid = self.store(('2', 50))
        pid = self.propose('2', bid)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE biz_share SET bp=6000 WHERE biz=? AND u='1'", (bid,))
            db.execute("UPDATE biz_share SET bp=4000 WHERE biz=? AND u='2'", (bid,))
        self.assertRaises(ValueError, self.act, '1', 'upgrade_yes', id=bid, proposal=pid)
        self.assertIsNone(self.card('1', bid)['upgrade'])
        self.assertEqual(self.status(pid), 'stale')

    def test_stale_on_level_change(self):
        bid = self.store(('2', 50))
        pid = self.propose('2', bid)
        with closing(self.connect()) as db, db:
            db.execute('UPDATE biz SET level=2 WHERE id=?', (bid,))
        self.assertIsNone(self.card('1', bid)['upgrade'])
        self.assertEqual(self.status(pid), 'stale')

    def test_poor_partner_cannot_agree(self):
        bid = self.store(('2', 40))
        pid = self.propose('1', bid)
        self.set_safe('2', 11_999)
        self.assertRaises(ValueError, self.act, '2', 'upgrade_yes', id=bid, proposal=pid)
        self.assertEqual(self.level(bid), 1)
        self.assertEqual(self.status(pid), 'open')
        self.assertFalse(self.card('2', bid)['upgrade']['agreed'])
        self.set_safe('2', 12_000)
        self.act('2', 'upgrade_yes', id=bid, proposal=pid)
        self.assertEqual(self.safe('2'), 0)
        self.assertEqual(self.level(bid), 2)

    def test_poor_proposer_cannot_propose(self):
        bid = self.store(('2', 40))
        self.set_safe('2', 11_999)
        self.assertRaises(ValueError, self.act, '2', 'upgrade', id=bid)
        with closing(self.connect()) as db:
            self.assertEqual(bank.first(db, 'SELECT count(*) FROM biz_upgrade'), 0)

    def test_final_charge_checks_everyone(self):
        bid = self.store(('2', 40))
        pid = self.propose('2', bid)
        self.set_safe('2', 100)                    # the proposer spent the money meanwhile
        before = self.safe('1')
        self.assertRaises(ValueError, self.act, '1', 'upgrade_yes', id=bid, proposal=pid)
        self.assertEqual(self.safe('1'), before)
        self.assertEqual(self.level(bid), 1)
        self.assertEqual(self.status(pid), 'open')
        self.assertFalse(self.card('1', bid)['upgrade']['agreed'])    # the yes was rolled back too
        self.set_safe('2', 12_000)
        self.act('1', 'upgrade_yes', id=bid, proposal=pid)
        self.assertEqual(self.level(bid), 2)
        self.assertEqual((before - self.safe('1'), self.safe('2')), (18_000, 0))

    def test_three_owners_need_everyone(self):
        bid = self.store(('2', 30), ('3', 30))         # 40/30/30
        start, fund = self.wallets('1', '2', '3'), self.fund()
        pid = self.propose('3', bid)
        self.assertEqual(self.card('1', bid)['upgrade']['waiting'], ['Аня', 'Боря'])
        r = self.act('1', 'upgrade_yes', id=bid, proposal=pid)
        self.assertIn('Боря', r['note'])
        self.assertEqual(self.level(bid), 1)
        self.assertEqual(self.wallets('1', '2', '3'), start)
        self.assertEqual(self.card('2', bid)['upgrade']['waiting'], ['Боря'])
        self.act('2', 'upgrade_yes', id=bid, proposal=pid)
        self.assertEqual(self.level(bid), 2)
        self.assertEqual(tuple(a - b for a, b in zip(start, self.wallets('1', '2', '3'))), (12_000, 9_000, 9_000))
        self.assertEqual(self.fund() - fund, self.COST)
        self.assertEqual(self.status(pid), 'done')

    def test_three_owners_one_declines_after_another_agreed(self):
        bid = self.store(('2', 30), ('3', 30))
        start = self.wallets('1', '2', '3')
        pid = self.propose('1', bid)
        self.act('2', 'upgrade_yes', id=bid, proposal=pid)
        self.act('3', 'upgrade_no', id=bid, proposal=pid)
        self.assertEqual(self.status(pid), 'declined')
        self.assertEqual(self.wallets('1', '2', '3'), start)
        self.assertEqual(self.level(bid), 1)

    def test_card_fields(self):
        bid = self.store(('2', 40))                     # 60/40
        c1, c2 = self.card('1', bid), self.card('2', bid)
        self.assertEqual((c1['part'], c2['part']), (18_000, 12_000))
        self.assertIsNone(c1['upgrade'])
        pid = self.propose('2', bid)
        u1, u2 = self.card('1', bid)['upgrade'], self.card('2', bid)['upgrade']
        common = dict(id=pid, level=2, cost=self.COST, starter='Боря', expires=self.t + business.UPGRADE_HOURS * 3600,
                      waiting=['Аня'])
        self.assertEqual(u1, dict(common, part=18_000, mine=False, agreed=False))
        self.assertEqual(u2, dict(common, part=12_000, mine=True, agreed=True))

    def test_card_at_top_level_has_no_part(self):
        bid = self.store()
        with closing(self.connect()) as db, db:
            db.execute('UPDATE biz SET level=? WHERE id=?', (len(business.LEVELS), bid))
        c = self.card('1', bid)
        self.assertIsNone(c['next'])
        self.assertNotIn('part', c)
        self.assertIsNone(c['upgrade'])
        self.assertRaises(ValueError, self.act, '1', 'upgrade', id=bid)

    def test_proposal_notifies_co_owners(self):
        bid = self.store(('2', 30), ('3', 30))
        with closing(self.connect()) as db:
            before = bank.first(db, 'SELECT coalesce(max(id),0) FROM sp_dm10')
            posts = bank.first(db, "SELECT count(*) FROM club_messages WHERE game='business'")
        self.propose('2', bid)
        with closing(self.connect()) as db:
            dms = db.execute('SELECT u,body FROM sp_dm10 WHERE id>? ORDER BY id', (before,)).fetchall()
            self.assertEqual(bank.first(db, "SELECT count(*) FROM club_messages WHERE game='business'"), posts + 1)
        self.assertEqual(sorted(u for u, _ in dms), ['1', '3'])
        body = dict(dms)
        self.assertIn('Боря', body['1'])
        self.assertIn(business.money(12_000), body['1'])
        self.assertIn(business.money(9_000), body['3'])
