"""P28 City. Offline game state and privacy checks, SQLite in a temporary directory."""
import unittest
from contextlib import closing

import bank
import city
import business
import gov
import joint
import test_gov
import test_joint
import test_world
from test_business import C


class CityRelease(unittest.TestCase):
    def fixture(self, cls):
        case = cls()
        self.addCleanup(case.doCleanups)
        case.setUp()
        return case

    def test_tower_consensus_and_rights(self):
        game = self.fixture(test_joint.Joint)
        h = game.make()
        before = game.status('3')
        self.assertEqual(before['groups'], [])
        self.assertEqual(before['towers'][0]['ids'], game.ids)
        self.assertNotIn('members', before['towers'][0])
        self.assertNotIn('balance', before['towers'][0])
        for owner, style in [('3', 1), ('1', 4), ('2', True)]:
            with self.assertRaises(ValueError):
                game.send(owner, 'jointLook', h=h, style=style, color=1)
        pid = game.proposal('1', 'jointLook', h=h, style=2, color=3)
        self.assertEqual(game.status('2')['towers'][0]['style'], 0)
        self.assertRaises(ValueError, game.vote, '3', pid)
        game.vote('2', pid)
        self.assertRaises(ValueError, game.vote, '2', pid)
        with closing(game.connect()) as db, db:
            business.schema(db)
            tower, = joint.skyline(db, C)
            self.assertEqual((tower['style'], tower['color']), (2, 3))
            self.assertEqual(joint.skyline(db, C-1), [])
            db.execute("UPDATE biz SET invested=80000000 WHERE id=?", (game.ids[0],))
            self.assertEqual(joint.skyline(db, C)[0]['tier'], 5)
            joint.close(db, C, h, game.t)
            self.assertIsNone(db.execute('SELECT * FROM city_hq45 WHERE h=?', (h,)).fetchone())
        self.assertEqual([game.safe(u) for u in '12'], [500000, 500000])

    def test_route_lifetime(self):
        game = self.fixture(test_world.City)
        src = game.act('1','buy',kind='farm')['mine'][0]['id']
        dst = game.act('2','buy',kind='coffee')['mine'][0]['id']
        game.change('1','configure',id=src,ask=800,zone=3,name='Ферма',tariff='normal')
        game.change('2','supply',id=dst,seller=src,n=800)
        route, = game.act('3','view')['city']['routes']
        self.assertEqual(route, dict(src=src, dst=dst, until=bank.day(game.t+7*bank.DAY)))
        self.assertFalse(game.act('3','view',t=game.t+8*bank.DAY)['city']['routes'])

    def test_current_bid_subcontract_and_five_stages(self):
        game = self.fixture(test_gov.Gov)
        cid = game.make(0, 20000)
        game.send('1','govBid',contract=cid,team='u1',price=10000,roles=[game.kiosk,game.flowers])
        def mine():
            return game.act('1','view')['gov']['contracts'][0]['mine'][0]
        self.assertEqual(mine()['ready'], [None, game.flowers])
        self.assertEqual((mine()['score'], mine()['ceiling']), (1333333, 7500))
        self.assertEqual(game.act('3','view')['gov']['contracts'][0]['mine'], [])
        game.send('2','govSub',contract=cid,team='u1',biz=game.kiosk,yes=True)
        self.assertEqual((mine()['score'], mine()['ceiling']), (1000000, 10000))
        for step in range(6):
            state = game.act('3','view',t=test_gov.MONDAY+gov.CLOSE+step*bank.DAY)['gov']
            p, = state['plaques']
            self.assertEqual((p['id'],p['parts']), (cid,step))
            self.assertEqual(bool(p['completed']),step==5)
            self.assertEqual(set(p),{'id','parts','title','winner','start','completed'})
        self.assertEqual(p['completed'], '2026-12-28')
        with game.db() as db:
            self.assertEqual(gov.info(db,C-1,'1',game.t)['plaques'],[])

    def test_management_needs_a_quarter(self):
        game = self.fixture(test_joint.Joint)
        with closing(game.connect()) as db, db:
            taxi = business.found(db, C, 'taxi', {'1': 9999, '2': 1}, game.t)
            kiosk = business.found(db, C, 'kiosk', {'1': 7500, '2': 2500}, game.t)
            fc = business.found(db, C, 'fc', {'1': 9900, '2': 100}, game.t)
            db.execute('INSERT INTO city_team VALUES(?,3,2)', (fc,))
        opts = dict(id=taxi, name='Угон', zone=0, tariff='normal')
        with self.assertRaisesRegex(ValueError, '25%'):
            game.send('2', 'configure', **opts)
        with self.assertRaisesRegex(ValueError, '25%'):
            game.send('2', 'team', id=fc, role=3, level=2, sell=True)
        with self.assertRaisesRegex(ValueError, '25%'):
            game.send('2', 'team', id=fc, role=0, level=0)
        game.send('2', 'configure', id=kiosk, name='Ровно четверть', zone=1, tariff='normal')
        game.send('1', 'configure', **dict(opts, name='Такси'))
        game.send('1', 'team', id=fc, role=3, level=2, sell=True)
        with closing(game.connect()) as db:
            self.assertEqual(city.plan(db, taxi, 'taxi')['brand'], 'Такси')
            self.assertEqual(city.team(db, fc)[3], 1)
        # with five equal holders the largest one (first in the list) still manages
        self.assertTrue(city.manages({'a': 2000, 'b': 2000, 'c': 2000, 'd': 2000, 'e': 2000}, 'a'))
        self.assertFalse(city.manages({'a': 2000, 'b': 2000, 'c': 2000, 'd': 2000, 'e': 2000}, 'b'))

    def test_no_supply_to_oneself_and_minimum_price(self):
        game = self.fixture(test_world.City)
        farm = game.act('1', 'buy', kind='farm')['mine'][0]['id']
        own = game.act('1', 'buy', kind='coffee')['mine'][-1]['id']
        for ask in (1, city.min_ask('farm') - 1, city.MAX_ASK + 1):
            with self.assertRaisesRegex(ValueError, 'Цена поставки от 780'):
                game.change('1', 'configure', id=farm, ask=ask, zone=3, name='Ферма', tariff='normal')
        game.change('1', 'configure', id=farm, ask=780, zone=3, name='Ферма', tariff='normal')
        with self.assertRaisesRegex(ValueError, 'самому себе'):
            game.change('1', 'supply', id=own, seller=farm, n=780)
        other = game.act('2', 'buy', kind='coffee')['mine'][0]['id']
        with closing(game.connect()) as db, db:   # an old price below the minimum cannot be bought
            db.execute('UPDATE city_plan SET supplier_price=1 WHERE biz=?', (farm,))
        with self.assertRaisesRegex(ValueError, 'ниже минимальной'):
            game.change('2', 'supply', id=other, seller=farm, n=1)
        with closing(game.connect()) as db, db:
            db.execute('UPDATE city_plan SET supplier_price=780 WHERE biz=?', (farm,))
        game.change('2', 'supply', id=other, seller=farm, n=780)
        d = bank.day(game.t + bank.DAY)
        with closing(game.connect()) as db, db:
            # a self-supply contract signed before the fix gives no demand
            db.execute('INSERT INTO city_contract VALUES(?,?,?,?,?)', (own, farm, 1, game.t, bank.day(game.t + 7 * bank.DAY)))
            self.assertIsNone(city.supply(db, own, d))
            self.assertEqual(city.supply(db, other, d)[0], farm)
            b = business.row(db, other)
            with_supply = city.effect(db, b, d, [])[0]
            db.execute("UPDATE biz SET status='sold' WHERE id=?", (farm,))
            self.assertIsNone(city.supply(db, other, d))           # a sold supplier no longer delivers
            self.assertLess(city.effect(db, b, d, [])[0], with_supply)
        self.assertFalse(game.act('3', 'view')['city']['routes'])
