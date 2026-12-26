"""Holdings 2.0 compatibility with production city and winter season."""
from pathlib import Path
import unittest

import board
import business
import city
import season
from test_season import Base, C, T0


class Integration(Base):
    def make_firm(self, kind, shares):
        return business.found(self.db, C, kind, shares, T0)

    def test_exact_share_does_not_grant_low_percentage_management(self):
        bid = self.make_firm('farm', {'1':990000, '2':10000})
        with self.assertRaisesRegex(ValueError, '25%'):
            city.action(self.db, C, '2', dict(op='configure', id=bid, zone=3, tariff='normal', name='Ферма', ask=0), T0)
        self.assertTrue(city.manages({'1':750000, '2':250000}, '2'))
        self.assertFalse(city.manages({'1':750001, '2':249999}, '2'))
        self.assertTrue(city.manages({'1':7500, '2':2500}, '2'))
        self.assertFalse(city.manages({'1':7501, '2':2499}, '2'))

    def test_shared_owners_block_supply_across_both_share_scales(self):
        farm = self.make_firm('farm', {'1':500010, '2':499990})
        pizza = self.make_firm('pizza', {'2':10000})
        other = self.make_firm('coffee', {'3':10000})
        self.assertTrue(city.shared(self.db, farm, pizza))
        self.assertTrue(city.shared(self.db, pizza, farm))
        self.assertFalse(city.shared(self.db, farm, other))
        with self.assertRaisesRegex(ValueError, 'самому себе'):
            city.supplier(self.db, C, pizza, 'pizza', farm, 1000)

    def test_season_recognizes_new_treasury_firms(self):
        self.make_firm('farm', {'1':10000})
        fine = self.make_firm('pizza', {'2':500010, '3':499990})
        self.assertTrue(season.has_firm(self.db, C, '2'))
        self.assertIn(fine, [r['id'] for r in season.firms(self.db, C, '2', T0)])
        self.assertNotIn(fine, [r['id'] for r in season.firms(self.db, C, '4', T0)])

    def test_board_reports_shared_supply_as_unavailable(self):
        farm = self.make_firm('farm', {'1':500010, '2':499990})
        pizza = self.make_firm('pizza', {'2':10000})
        h = self.db.execute("INSERT INTO joint38(c,name,badge) VALUES(?,'Север','◆')", (C,)).lastrowid
        self.db.executemany('INSERT INTO joint_firm38(biz,h) VALUES(?,?)', [(farm,h),(pizza,h)])
        self.db.executemany('INSERT INTO joint_member38(h,u) VALUES(?,?)', [(h,'1'),(h,'2')])
        group, = board.info(self.db, C, '2', T0)['groups']
        flow, = group['flows']
        self.assertEqual(flow['state'], 'blocked')


class Packaging(unittest.TestCase):
    def test_docker_copies_all_holding_ui_modules(self):
        docker = Path(__file__).with_name('Dockerfile').read_text()
        for path in ('board.js', 'treasury.js', 'expansion.js'):
            self.assertTrue(any(path in line.split() for line in docker.splitlines() if line.startswith('COPY ')), path)
