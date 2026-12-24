"""Госзаказ: weekly city contracts. Run with python -m unittest test_gov."""
from contextlib import closing
from datetime import datetime
from time import time_ns
from unittest import mock
import unittest
import json

import bank
import business as biz
import city
import gov
import test_business
from test_business import C

MONDAY = int(datetime(2026, 12, 21, tzinfo=bank.MSK).timestamp())
HOUR = 3600


class Scenarios(unittest.TestCase):
    def test_list_and_kinds(self):
        self.assertEqual(len(gov.SCENARIOS), 50)
        self.assertEqual([sum(s[0] == x for s in gov.SCENARIOS) for x in (1, 2, 3)], [20, 18, 12])
        for i, (tier, title, lo, hi, _) in enumerate(gov.SCENARIOS):
            self.assertTrue(1 <= lo <= hi and hi * 1000 <= gov.CAP, title)
            rs = gov.roles(i)
            self.assertTrue(2 <= len(rs) <= 4, title)
            for name, kinds in rs:
                self.assertTrue(name and kinds)
                for k in kinds:
                    self.assertIn(k, biz.KINDS, title)
        self.assertEqual(gov.SCENARIOS[49][1:4], ('Чемпионат мира', 650, 800))

    def test_tier_schedule(self):
        self.assertEqual(gov.START, '2026-12-21')
        for d, tier in [('2026-12-21', 1), ('2027-01-03', 1), ('2027-01-04', 2), ('2027-01-17', 2), ('2027-01-18', 3), ('2027-06-01', 3)]:
            self.assertEqual(gov.tiers(d), tier, d)


class Gov(unittest.TestCase):
    act = test_business.Business.act
    safe = test_business.Business.safe

    def setUp(self):
        test_business.Business.setUp(self)
        self.t = MONDAY + 10 * HOUR
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO economy37(c,started,last_week) VALUES(?,?,?)', (C, self.t, bank.week(self.t)))
            self.pizza = biz.found(db, C, 'pizza', {'1': 10000}, self.t)
            self.flowers = biz.found(db, C, 'flowers', {'1': 10000}, self.t)
            self.kiosk = biz.found(db, C, 'kiosk', {'2': 10000}, self.t)
            self.store = biz.found(db, C, 'store', {'2': 10000}, self.t)
            db.execute("DELETE FROM club_messages")

    def db(self):
        return closing(self.connect())

    def send(self, u, op, t=None, **kw):
        kw.setdefault('requestId', str(time_ns()))
        return self.act(u, op, t=t or self.t, **kw)

    def fund(self):
        with self.db() as db:
            return bank.fund_total(db, C)

    def contracts(self, status=None):
        with self.db() as db:
            ids = [i for i, in db.execute('SELECT id FROM gov_contract WHERE c=?' + (' AND status=?' if status else '') + ' ORDER BY id',
                                          (C, status) if status else (C,))]
            return [gov.contract(db, i) for i in ids]

    def make(self, scenario, budget, t=None):
        """Put one known contract on the board instead of the weekly draw."""
        t = t or self.t
        w = bank.week(t)
        with self.db() as db, db:
            db.execute('INSERT OR IGNORE INTO gov_week VALUES(?,?)', (C, w))
            return db.execute('INSERT INTO gov_contract(c,w,scenario,tier,budget,deadline,t) VALUES(?,?,?,?,?,?,?)',
                              (C, w, scenario, gov.SCENARIOS[scenario][0], budget, w + gov.CLOSE, t)).lastrowid

    def posts(self):
        with self.db() as db:
            return [x for x, in db.execute("SELECT text FROM club_messages WHERE game='business' ORDER BY rowid")]

    def test_teams_holdings_and_solo(self):
        with self.db() as db, db:
            shared = biz.found(db, C, 'gas', {'1': 6000, '3': 4000}, self.t)
            all_ = gov.teams(db, C)
            self.assertEqual(set(all_), {'u1', 'u2'})
            self.assertEqual(sorted(b['id'] for b in all_['u1']['firms']), sorted([self.pizza, self.flowers, shared]))
            h = db.execute("INSERT INTO joint38(c,name,badge) VALUES(?,'Маяк','◆')", (C,)).lastrowid
            db.executemany('INSERT INTO joint_firm38 VALUES(?,?)', [(self.pizza, h), (self.kiosk, h)])
            db.executemany('INSERT INTO joint_member38(h,u) VALUES(?,?)', [(h, '1'), (h, '2')])
            all_ = gov.teams(db, C)
            self.assertEqual(sorted(b['id'] for b in all_['h' + str(h)]['firms']), sorted([self.pizza, self.kiosk]))
            self.assertEqual(all_['h' + str(h)]['members'], {'1', '2'})
            self.assertNotIn(self.pizza, [b['id'] for b in all_['u1']['firms']])

    def test_monday_draw_tier_one_and_two_teams(self):
        before = self.fund()
        self.act('1', 'view')
        drawn = self.contracts()
        self.assertEqual(len(drawn), 2)
        self.assertEqual(len({g['scenario'] for g in drawn}), 2)
        with self.db() as db:
            all_ = gov.teams(db, C)
            for g in drawn:
                tier, title, lo, hi, _ = gov.SCENARIOS[g['scenario']]
                self.assertEqual(tier, 1)
                self.assertTrue(lo * 1000 <= g['budget'] <= hi * 1000 and g['budget'] % 1000 == 0)
                self.assertGreaterEqual(sum(gov.fits(x, g['scenario']) for x in all_.values()), 2)
                self.assertEqual(g['deadline'], MONDAY + 2 * 86400 + 20 * HOUR)
        self.assertLessEqual(sum(g['budget'] for g in drawn), before)
        self.assertEqual(self.fund(), before)
        self.assertIn('Госзаказы недели', self.posts()[0])
        self.act('1', 'view', t=self.t + HOUR)
        self.assertEqual(len(self.contracts()), 2)
        self.assertEqual(len(self.posts()), 1)
        view = self.act('2', 'view')['gov']
        self.assertEqual(len(view['contracts']), 2)
        self.assertEqual(view['tier'], 1)
        self.assertEqual([x['key'] for x in view['teams']], ['u2'])

    def test_no_draw_for_one_team_or_late_week(self):
        with self.db() as db, db:
            db.execute("UPDATE biz SET status='sold' WHERE id IN (?,?)", (self.kiosk, self.store))
        self.act('1', 'view')
        self.assertEqual(self.contracts(), [])
        with self.db() as db, db:
            db.execute("UPDATE biz SET status='live' WHERE id IN (?,?)", (self.kiosk, self.store))
        self.act('1', 'view', t=MONDAY + 7 * 86400 + 2 * 86400 + 21 * HOUR)    # next week, after Wednesday 20:00
        self.assertEqual(self.contracts(), [])
        self.act('1', 'view', t=MONDAY + 14 * 86400 + HOUR)
        self.assertEqual(len(self.contracts()), 2)

    def test_tier_two_opens_on_january_4(self):
        with self.db() as db, db:
            bar = biz.found(db, C, 'bar', {'1': 10000}, self.t)
            book = biz.found(db, C, 'book', {'2': 10000}, self.t)
            slots = biz.found(db, C, 'slots', {'1': 10000}, self.t)
            club = biz.found(db, C, 'club', {'2': 10000}, self.t)
            for b in (self.pizza, self.flowers, self.kiosk, self.store):
                db.execute("UPDATE biz SET status='sold' WHERE id=?", (b,))
            jan4 = int(datetime(2027, 1, 4, 9, tzinfo=bank.MSK).timestamp())
            self.assertEqual(gov.eligible(db, C, gov.tiers(bank.day(self.t))), [])
            self.assertIn(20, gov.eligible(db, C, gov.tiers(bank.day(jan4))))   # Футбольный вечер

    def test_fund_limits_budget(self):
        with self.db() as db, db:
            db.execute("INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?,'',?,'admin',?,'test')", (C, self.t, -self.fund() + 15_000))
        with mock.patch.object(gov, 'randbelow', return_value=0):
            self.act('1', 'view')
        drawn = self.contracts()
        self.assertEqual(len(drawn), 1)
        self.assertLessEqual(drawn[0]['budget'], 15_000)
        self.assertEqual(self.fund(), 15_000)

    def test_bid_rules(self):
        cid = self.make(0, 20_000)    # День города: угощение (pizza, kiosk), оформление (flowers, store)
        bid = lambda u, team, roles, price=15_000: self.send(u, 'govBid', contract=cid, team=team, price=price, roles=roles)
        self.assertRaises(ValueError, bid, '1', 'u2', [self.kiosk, None])
        self.assertRaises(ValueError, bid, '3', 'u1', [self.pizza, None])
        self.assertRaises(ValueError, bid, '1', 'u1', [self.flowers, None])          # wrong kind for the role
        self.assertRaises(ValueError, bid, '1', 'u1', [self.store, None])            # another team's firm of the wrong kind
        self.assertRaises(ValueError, bid, '1', 'u1', [None, None])
        self.assertRaises(ValueError, bid, '1', 'u1', [self.pizza])
        self.assertRaises(ValueError, bid, '1', 'u1', [self.pizza, self.flowers], 20_001)
        self.assertRaises(ValueError, bid, '1', 'u1', [self.pizza, self.flowers], 0)
        bid('1', 'u1', [self.pizza, self.flowers])
        bid('1', 'u1', [self.pizza, self.flowers], 14_000)
        other = self.make(15, 20_000)    # Корпоратив: еда (pizza, coffee), оформление (flowers, store)
        self.assertRaises(ValueError, self.send, '1', 'govBid', contract=other, team='u1', price=1000, roles=[self.pizza, None])
        mine = self.act('1', 'view')['gov']['contracts']
        g = next(x for x in mine if x['id'] == cid)
        self.assertEqual(g['bids'], 1)
        self.assertEqual(g['mine'][0]['price'], 14_000)
        theirs = next(x for x in self.act('2', 'view')['gov']['contracts'] if x['id'] == cid)
        self.assertEqual(theirs['mine'], [])
        self.assertEqual(theirs['bids'], 1)
        self.send('1', 'govCancel', contract=cid, team='u1')
        self.assertRaises(ValueError, self.send, '1', 'govCancel', contract=cid, team='u1')
        late = MONDAY + gov.CLOSE
        self.assertRaises(ValueError, self.send, '1', 'govBid', t=late, contract=cid, team='u1', price=1000, roles=[self.pizza, None])

    def test_lowest_score_wins_with_levels_and_payment(self):
        cid = self.make(0, 20_000)
        with self.db() as db, db:
            db.execute('UPDATE biz SET level=3 WHERE id=?', (self.pizza,))     # 2 upgrades: −10%
        self.send('1', 'govBid', contract=cid, team='u1', price=16_000, roles=[self.pizza, self.flowers])   # 14 400 in the count
        self.send('2', 'govBid', contract=cid, team='u2', price=15_000, roles=[self.kiosk, self.store])
        fund = self.fund()
        close = MONDAY + gov.CLOSE
        self.act('3', 'view', t=close)
        g = self.contracts()[0]
        self.assertEqual((g['status'], g['team'], g['price'], g['pay'], g['firms_pay'], g['bids']), ('active', 'u1', 16_000, 16_000, 16_000, 2))
        self.assertEqual(self.fund(), fund - 16_000)
        self.assertIn('выиграл Аня', self.posts()[-1])
        with self.db() as db, db:
            self.assertTrue(gov.busy(db, self.pizza))
        self.assertRaises(ValueError, self.send, '1', 'sell', t=close, id=self.pizza)
        day = 86400
        for n in range(1, 6):
            self.act('3', 'view', t=close + n * day)
        with self.db() as db:
            paid = [r for r in db.execute('SELECT biz,share,paid FROM gov_role WHERE contract=?', (cid,))]
            self.assertEqual(sorted(paid), sorted([(self.pizza, 8000, 8000), (self.flowers, 8000, 8000)]))
            gov_log = db.execute("SELECT count(*),sum(n) FROM biz_log WHERE label LIKE 'Госзаказ%'").fetchone()
            self.assertEqual(gov_log, (10, 16_000))
            self.assertFalse(gov.busy(db, self.pizza))
        self.assertEqual(self.contracts()[0]['status'], 'done')
        with self.db() as db:
            self.assertEqual(biz.row(db, self.pizza)['kassa'], 0)    # paid out to the owner with the daily collection
            got = bank.first(db, "SELECT coalesce(sum(delta),0) FROM b11_tx WHERE c=? AND u='1' AND kind='biz' AND t>?", C, close)
        self.assertGreaterEqual(got, 16_000)
        self.send('1', 'sell', t=close + 6 * day, id=self.pizza)

    def test_single_bid_cap_and_empty_role(self):
        cid = self.make(0, 20_000)
        self.send('2', 'govBid', contract=cid, team='u2', price=19_000, roles=[self.kiosk, None])
        fund = self.fund()
        self.act('3', 'view', t=MONDAY + gov.CLOSE)
        g = self.contracts()[0]
        self.assertEqual((g['pay'], g['firms_pay'], g['bids']), (16_000, 12_000, 1))   # 80% of the budget, 25% stays in the fund
        self.assertEqual(self.fund(), fund - 12_000)
        self.assertIn('25% в фонд', self.posts()[-1])

    def test_no_bids_roll_over(self):
        cid = self.make(0, 20_000)
        self.act('3', 'view', t=MONDAY + gov.CLOSE)
        self.assertEqual(self.contracts()[0]['status'], 'void')
        self.assertIn('переходит на следующую неделю', self.posts()[-1])
        with self.db() as db:
            self.assertEqual(bank.first(db, 'SELECT n FROM gov_carry WHERE c=?', C), 20_000)
        self.act('3', 'view', t=MONDAY + 7 * 86400 + HOUR)
        new = self.contracts('open')
        self.assertEqual(new[0]['carry'], 20_000)
        lo, hi = gov.SCENARIOS[new[0]['scenario']][2:4]
        self.assertTrue(lo * 1000 + 20_000 <= new[0]['budget'] <= hi * 1000 + 20_000)
        with self.db() as db:
            self.assertEqual(bank.first(db, 'SELECT n FROM gov_carry WHERE c=?', C), 0)

    def test_firm_that_leaves_returns_its_parts(self):
        cid = self.make(0, 20_000)
        self.send('1', 'govBid', contract=cid, team='u1', price=10_000, roles=[self.pizza, self.flowers])
        close = MONDAY + gov.CLOSE
        self.act('3', 'view', t=close)
        self.act('3', 'view', t=close + 86400)
        fund = self.fund()
        with self.db() as db, db:
            db.execute("UPDATE biz SET status='merged' WHERE id=?", (self.flowers,))
        self.act('3', 'view', t=close + 5 * 86400)
        self.assertEqual(self.fund(), fund + 4000)
        with self.db() as db:
            rows = dict((b, (p, g)) for b, p, g in db.execute('SELECT biz,paid,gone FROM gov_role WHERE contract=?', (cid,)))
        self.assertEqual(rows, {self.pizza: (5000, 0), self.flowers: (1000, 1)})

    def test_award_skips_firms_that_left_the_team(self):
        cid = self.make(0, 20_000)
        self.send('1', 'govBid', contract=cid, team='u1', price=10_000, roles=[self.pizza, self.flowers])
        with self.db() as db, db:
            db.execute("UPDATE biz_share SET u='3' WHERE biz=?", (self.flowers,))
        self.act('3', 'view', t=MONDAY + gov.CLOSE)
        g = self.contracts()[0]
        self.assertEqual((g['pay'], g['firms_pay']), (10_000, 7_500))   # own price under the 80% cap, one empty role


    def sub(self, cid, team, biz_id):
        with self.db() as db:
            r = db.execute('SELECT owner,status FROM gov_sub WHERE contract=? AND team=? AND biz=?', (cid, team, biz_id)).fetchone()
        return r

    def test_subcontract_confirmed_gets_paid(self):
        cid = self.make(0, 20_000)    # День города: угощение (pizza, kiosk), оформление (flowers, store)
        out = self.send('1', 'govBid', contract=cid, team='u1', price=12_000, roles=[self.kiosk, self.flowers])
        self.assertIn('Ждём подтверждения подряда: 1', out['note'])
        self.assertEqual(self.sub(cid, 'u1', self.kiosk), ('u2', 'wait'))
        self.assertIn('зовёт на подряд Боря', self.posts()[-1])
        asks = next(x for x in self.act('2', 'view')['gov']['contracts'] if x['id'] == cid)['asks']
        self.assertEqual([(a['team'], a['biz'], a['role'], a['status']) for a in asks], [('u1', self.kiosk, 'угощение', 'wait')])
        self.assertNotIn('price', asks[0])
        self.assertRaises(ValueError, self.send, '3', 'govSub', contract=cid, team='u1', biz=self.kiosk, yes=True)
        self.assertRaises(ValueError, self.send, '1', 'govSub', contract=cid, team='u1', biz=self.kiosk, yes=True)
        self.send('2', 'govSub', contract=cid, team='u1', biz=self.kiosk, yes=True)
        self.assertEqual(self.sub(cid, 'u1', self.kiosk), ('u2', 'yes'))
        mine = next(x for x in self.act('1', 'view')['gov']['contracts'] if x['id'] == cid)['mine'][0]
        self.assertEqual(mine['subs'], {str(self.kiosk): 'yes'})
        # changing only the price keeps the confirmation
        self.send('1', 'govBid', contract=cid, team='u1', price=11_000, roles=[self.kiosk, self.flowers])
        self.assertEqual(self.sub(cid, 'u1', self.kiosk), ('u2', 'yes'))
        close = MONDAY + gov.CLOSE
        self.act('3', 'view', t=close)
        g = self.contracts()[0]
        self.assertEqual((g['team'], g['pay'], g['firms_pay']), ('u1', 11_000, 11_000))
        self.assertIn('Киоск · подряд', self.posts()[-1])
        for n in range(1, 6):
            self.act('3', 'view', t=close + n * 86400)
        with self.db() as db:
            paid = dict(db.execute('SELECT biz,paid FROM gov_role WHERE contract=?', (cid,)))
            self.assertEqual(paid, {self.kiosk: 5500, self.flowers: 5500})
            self.assertEqual(biz.row(db, self.kiosk)['kassa'], 0)    # paid out to the kiosk owner by shares
        done = next(x for x in self.act('2', 'view', t=close + 5 * 86400)['gov']['contracts'] if x['id'] == cid)
        self.assertEqual([f['sub'] for f in done['firms']], [True, False])

    def test_unconfirmed_or_declined_subcontract_is_an_empty_role(self):
        cid = self.make(0, 20_000)
        self.send('1', 'govBid', contract=cid, team='u1', price=12_000, roles=[self.kiosk, self.flowers])
        self.send('2', 'govSub', contract=cid, team='u1', biz=self.kiosk, yes=False)
        self.assertEqual(self.sub(cid, 'u1', self.kiosk), ('u2', 'no'))
        self.act('3', 'view', t=MONDAY + gov.CLOSE)
        g = self.contracts()[0]
        self.assertEqual((g['pay'], g['firms_pay']), (12_000, 9_000))    # one empty role: 25% stays in the fund
        with self.db() as db:
            self.assertEqual(dict(db.execute('SELECT biz,share FROM gov_role WHERE contract=?', (cid,))), {self.flowers: 9_000})

    def test_subcontract_only_bid_without_confirmation_is_dropped(self):
        cid = self.make(0, 20_000)
        self.send('1', 'govBid', contract=cid, team='u1', price=12_000, roles=[self.kiosk, None])
        self.act('3', 'view', t=MONDAY + gov.CLOSE)
        self.assertEqual(self.contracts()[0]['status'], 'void')

    def test_subcontract_one_firm_one_contract(self):
        a = self.make(0, 20_000)
        b = self.make(15, 20_000)     # Корпоратив: еда (pizza, coffee), оформление (flowers, store)
        # an unconfirmed request does not block the owner
        self.send('1', 'govBid', contract=a, team='u1', price=12_000, roles=[self.pizza, self.store])
        self.send('2', 'govBid', contract=b, team='u2', price=12_000, roles=[None, self.store])
        self.assertRaises(ValueError, self.send, '2', 'govSub', contract=a, team='u1', biz=self.store, yes=True)
        self.send('2', 'govCancel', contract=b, team='u2')
        self.send('2', 'govSub', contract=a, team='u1', biz=self.store, yes=True)
        self.assertRaises(ValueError, self.send, '2', 'govBid', contract=b, team='u2', price=12_000, roles=[None, self.store])
        # dropping the firm from the bid cancels the request
        self.send('1', 'govBid', contract=a, team='u1', price=12_000, roles=[self.pizza, self.flowers])
        self.assertIsNone(self.sub(a, 'u1', self.store))
        self.send('2', 'govBid', contract=b, team='u2', price=12_000, roles=[None, self.store])
        self.assertRaises(ValueError, self.send, '1', 'govBid', contract=a, team='u1', price=12_000, roles=[self.pizza, self.store])
        self.send('2', 'govCancel', contract=b, team='u2')
        self.send('1', 'govBid', contract=a, team='u1', price=12_000, roles=[self.pizza, self.store])
        self.send('1', 'govCancel', contract=a, team='u1')
        self.assertIsNone(self.sub(a, 'u1', self.store))

    def test_subcontract_firm_sold_after_confirmation_does_not_count(self):
        cid = self.make(0, 20_000)
        self.send('1', 'govBid', contract=cid, team='u1', price=12_000, roles=[self.pizza, self.store])
        self.send('2', 'govSub', contract=cid, team='u1', biz=self.store, yes=True)
        with self.db() as db, db:
            db.execute("UPDATE biz_share SET u='3' WHERE biz=?", (self.store,))
        self.act('3', 'view', t=MONDAY + gov.CLOSE)
        with self.db() as db:
            self.assertEqual(list(dict(db.execute('SELECT biz,share FROM gov_role WHERE contract=?', (cid,)))), [self.pizza])


    def award_now(self):
        self.act('3', 'view', t=MONDAY + gov.CLOSE)
        return self.contracts()[0]

    def test_full_team_beats_cheaper_half_team(self):
        cid = self.make(0, 22_000)   # День города: угощение (pizza, kiosk), оформление (flowers, store)
        self.send('1', 'govBid', contract=cid, team='u1', price=21_999, roles=[self.pizza, self.flowers])
        self.send('2', 'govBid', contract=cid, team='u2', price=17_000, roles=[self.kiosk, None])   # counts as 22 666
        g = self.award_now()
        self.assertEqual((g['team'], g['pay'], g['firms_pay']), ('u1', 21_999, 21_999))

    def test_half_team_still_wins_when_really_cheaper(self):
        cid = self.make(0, 22_000)
        self.send('1', 'govBid', contract=cid, team='u1', price=21_999, roles=[self.pizza, self.flowers])
        self.send('2', 'govBid', contract=cid, team='u2', price=16_000, roles=[self.kiosk, None])   # counts as 21 333
        g = self.award_now()
        self.assertEqual((g['team'], g['pay'], g['firms_pay']), ('u2', 16_000, 12_000))

    def test_price_floor_is_half_the_budget(self):
        cid = self.make(0, 22_000)
        with self.assertRaisesRegex(ValueError, '11 000'):
            self.send('1', 'govBid', contract=cid, team='u1', price=10_999, roles=[self.pizza, self.flowers])
        self.send('1', 'govBid', contract=cid, team='u1', price=11_000, roles=[self.pizza, self.flowers])
        with self.db() as db, db:   # an old bid below the floor no longer takes part
            db.execute('UPDATE gov_bid SET price=1 WHERE contract=?', (cid,))
        self.assertEqual(self.award_now()['status'], 'void')

    def test_one_business_one_bid_per_contract(self):
        cid = self.make(0, 22_000)
        self.send('2', 'govBid', contract=cid, team='u2', price=20_000, roles=[self.kiosk, None])
        with self.assertRaisesRegex(ValueError, 'уже поставили'):
            self.send('1', 'govBid', contract=cid, team='u1', price=20_000, roles=[self.kiosk, self.flowers])
        self.send('2', 'govCancel', contract=cid, team='u2')
        self.send('1', 'govBid', contract=cid, team='u1', price=20_000, roles=[self.kiosk, self.flowers])
        self.send('2', 'govSub', contract=cid, team='u1', biz=self.kiosk, yes=True)
        with self.assertRaisesRegex(ValueError, 'на подряде'):
            self.send('2', 'govBid', contract=cid, team='u2', price=15_000, roles=[self.kiosk, None])

    def test_cannot_confirm_a_business_already_in_own_bid(self):
        cid = self.make(0, 22_000)
        self.send('1', 'govBid', contract=cid, team='u1', price=20_000, roles=[self.kiosk, self.flowers])   # waits for u2
        self.send('2', 'govBid', contract=cid, team='u2', price=15_000, roles=[self.kiosk, None])
        with self.assertRaisesRegex(ValueError, 'уже в вашей заявке'):
            self.send('2', 'govSub', contract=cid, team='u1', biz=self.kiosk, yes=True)

    def test_existing_double_use_counts_for_the_owner_and_is_announced(self):
        cid = self.make(0, 22_000)
        self.send('1', 'govBid', contract=cid, team='u1', price=15_000, roles=[self.kiosk, self.flowers])
        self.send('2', 'govSub', contract=cid, team='u1', biz=self.kiosk, yes=True)
        with self.db() as db, db:   # what the old rules allowed: the owner also bids with the same business
            db.execute('INSERT INTO gov_bid VALUES(?,?,?,?,?,?)', (cid, 'u2', '2', 16_000, json.dumps([self.kiosk, None]), self.t))
            db.execute('DELETE FROM gov_notice')
            db.execute('DELETE FROM club_messages')
        self.act('3', 'view')
        notes = [p for p in self.posts() if 'новые правила' in p]
        self.assertEqual(len(notes), 1)
        self.assertIn('засчитан своему владельцу', notes[0])
        self.act('3', 'view')
        self.assertEqual(len([p for p in self.posts() if 'новые правила' in p]), 1)   # once
        g = self.award_now()   # the kiosk stays with its owner: u1 counts 15 000 / 0.75 = 20 000, u2 16 000 / 0.75 = 21 333
        self.assertEqual(g['team'], 'u1')
        with self.db() as db:
            self.assertEqual([b for b, in db.execute('SELECT biz FROM gov_role WHERE contract=?', (cid,))], [self.flowers])


    def test_prices_stay_sealed(self):
        cid = self.make(0, 22_000)
        self.send('1', 'govBid', contract=cid, team='u1', price=19_500, roles=[self.pizza, self.flowers])
        self.send('2', 'govBid', contract=cid, team='u2', price=20_500, roles=[self.kiosk, self.store])
        self.award_now()
        post = self.posts()[-1]
        self.assertIn('выиграл Аня', post)
        self.assertNotIn('19 500', post)
        self.assertNotIn('₽', post)
        close = MONDAY + gov.CLOSE
        seen = lambda u: next(x for x in self.act(u, 'view', t=close)['gov']['contracts'] if x['id'] == cid)
        self.assertEqual((seen('1')['price'], seen('1')['firmsPay']), (19_500, 19_500))
        other = seen('2')
        self.assertEqual((other['price'], other['pay'], other['firmsPay']), (None, None, None))
        self.assertTrue(all(f['share'] is None for f in other['firms']))
        self.assertNotIn('19 500', ' '.join(self.posts()))


    def holding(self, db, name, members, firms):
        h = db.execute("INSERT INTO joint38(c,name,badge) VALUES(?,?,'◆')", (C, name)).lastrowid
        db.executemany('INSERT INTO joint_firm38 VALUES(?,?)', [(f, h) for f in firms])
        db.executemany('INSERT INTO joint_member38(h,u) VALUES(?,?)', [(h, x) for x in members])
        return 'h' + str(h)

    def test_one_player_in_two_teams_is_still_a_single_bid(self):
        cid = self.make(0, 20_000)    # День города: угощение (pizza, kiosk), оформление (flowers, store)
        with self.db() as db, db:
            kiosk = biz.found(db, C, 'kiosk', {'1': 5000, '3': 5000}, self.t)
            store = biz.found(db, C, 'store', {'1': 5000, '3': 5000}, self.t)
            team = self.holding(db, 'Двойник', ('1', '3'), (kiosk, store))
        self.send('1', 'govBid', contract=cid, team='u1', price=20_000, roles=[self.pizza, self.flowers])
        self.send('1', 'govBid', contract=cid, team=team, price=20_000, roles=[kiosk, None])   # a decoy of the same player
        g = self.award_now()
        self.assertEqual((g['team'], g['bids'], g['pay'], g['firms_pay']), ('u1', 2, 16_000, 16_000))   # 80% cap still applies

    def test_rival_teams_need_no_common_member(self):
        with self.db() as db, db:
            db.execute("UPDATE biz SET status='sold' WHERE id IN (?,?)", (self.kiosk, self.store))
            kiosk = biz.found(db, C, 'kiosk', {'1': 5000, '3': 5000}, self.t)
            store = biz.found(db, C, 'store', {'1': 5000, '3': 5000}, self.t)
            self.holding(db, 'Двойник', ('1', '3'), (kiosk, store))
            self.assertEqual(len(gov.teams(db, C)), 2)
            self.assertNotIn(0, gov.eligible(db, C, 1))      # u1 and a holding with u1 are not two competitors
            self.assertTrue(gov.rivals([{'1'}, {'1', '3'}, {'2'}]))
            self.assertFalse(gov.rivals([{'1'}, {'1', '3'}]))
            db.execute("UPDATE biz SET status='live' WHERE id=?", (self.kiosk,))
            self.assertIn(0, gov.eligible(db, C, 1))

    def test_business_on_subcontract_for_one_team_only(self):
        cid = self.make(0, 20_000)
        with self.db() as db, db:
            flowers = biz.found(db, C, 'flowers', {'3': 10000}, self.t)
        self.send('1', 'govBid', contract=cid, team='u1', price=15_000, roles=[self.kiosk, self.flowers])
        self.send('3', 'govBid', contract=cid, team='u3', price=14_000, roles=[self.kiosk, flowers])
        self.send('2', 'govSub', contract=cid, team='u1', biz=self.kiosk, yes=True)
        with self.assertRaisesRegex(ValueError, 'на подряде у другой команды'):
            self.send('2', 'govSub', contract=cid, team='u3', biz=self.kiosk, yes=True)
        self.assertEqual(self.sub(cid, 'u3', self.kiosk), ('u2', 'wait'))
        self.send('2', 'govSub', contract=cid, team='u1', biz=self.kiosk, yes=True)    # confirming again is fine
        with self.db() as db, db:   # a double confirmation from before the fix: the first one keeps the business
            db.execute("UPDATE gov_sub SET status='yes',t=? WHERE contract=? AND team='u3'", (self.t + 1, cid))
        g = self.award_now()       # u3 counts as 14 000 / 0.75 = 18 667 and loses to u1 at 15 000
        self.assertEqual(g['team'], 'u1')
        with self.db() as db:
            self.assertEqual(sorted(b for b, in db.execute('SELECT biz FROM gov_role WHERE contract=?', (cid,))),
                             sorted([self.kiosk, self.flowers]))

    def test_gov_income_leaves_the_turnover_ceiling(self):
        with self.db() as db, db:
            slots = biz.found(db, C, 'slots', {'1': 10000}, self.t)
        cid = self.make(30, 26_000)    # Ночь казино: автоматы (slots), бар (bar, club)
        self.send('1', 'govBid', contract=cid, team='u1', price=20_000, roles=[slots, None])
        close = MONDAY + gov.CLOSE
        for n in range(4):             # Wednesday award, Thursday to Saturday: three parts of 15 000 / 5
            self.act('3', 'view', t=close + n * 86400)
        at = close + 3 * 86400
        with self.db() as db, db:
            b = biz.row(db, slots)
            self.assertEqual((b['week_in'], b['week_gov']), (9_000, 9_000))
            cap = biz.spec_for('slots', True)['cap']
            got = biz.earn(db, b, 10**9, at, 'Казино', retained=10**9)
            self.assertEqual(got, cap)                                    # the whole ceiling is still there
            self.assertEqual(biz.row(db, slots)['week_in'], cap + 9_000)  # reports still show both incomes
            self.assertEqual(biz.earn(db, b, 10**9, at, 'Казино', retained=10**9), 0)
            next_week = biz.week_of(db, biz.row(db, slots), close + 5 * 86400)
            self.assertEqual((next_week['week_in'], next_week['week_gov']), (0, 0))


if __name__ == '__main__':
    unittest.main()
