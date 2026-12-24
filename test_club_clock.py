"""Turn clock on wallet tables. Run with python -m unittest test_club_clock."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import json
import tempfile
import unittest

import bank
import club
import game
import server

C = -401
NOON = bank.midnight('2026-12-21') + 13 * 3600


class Clock(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        override = patch.object(server, 'DB', str(Path(temp.name) / 'game.sqlite'))
        override.start()
        self.addCleanup(override.stop)
        server.setup()
        self.now = NOON
        clock = patch('time.time', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        with closing(server.connect()) as db, db:
            db.execute("INSERT INTO rooms VALUES('room',?,?)", (C, json.dumps(game.lobby())))
            for u in '12':
                bank.ensure(db, C, u, 'User ' + u)
                bank.log(db, C, u, NOON, 'award', 50000, 50000, 'start')

    def club(self, uid, k, op='view', **extra):
        login = lambda raw: ('room', raw, 'User ' + raw, '')
        view = club.transact(server.connect, login, dict(auth=uid, k=k, op='view'))
        if op == 'view':
            return view
        return club.transact(server.connect, login, dict(auth=uid, k=k, op=op, rev=view['rev'], **extra))

    def start_21(self):
        for u in '12':
            self.club(u, '21', 'join')
        for u in '12':
            self.club(u, '21', 'ready')
        return self.club('1', '21', 'start')

    def test_cancel_toggles_do_not_buy_time(self):
        v = self.start_21()
        self.assertEqual(v['phase'], 'game')
        stalling = v['actor']
        self.now += 50
        self.club(stalling, '21', 'cancel')
        self.club(stalling, '21', 'cancel')
        self.now += 15
        other = '2' if stalling == '1' else '1'
        v = self.club(other, '21')
        self.assertTrue(v.get('moved10'))
        self.assertNotEqual(v.get('actor'), stalling)

    def test_wallet_table_cannot_switch_the_clock_off(self):
        self.club('1', 'poker', 'join')
        with self.assertRaises(ValueError):
            self.club('1', 'poker', 'config10', field='timer10', n=0)
        self.club('1', 'poker', 'config10', field='timer10', n=30)
        self.assertEqual(self.club('1', 'poker')['timer10'], 30)

    def test_old_table_without_clock_still_gets_one(self):
        self.assertEqual(club.limit10(dict(k='poker', timer10=0)), club.TIMER['poker'])
        self.assertEqual(club.limit10(dict(k='poker', timer10=0, tour=True)), 0)
        self.assertEqual(club.limit10(dict(k='city', timer10=0)), 0)


if __name__ == '__main__':
    unittest.main()
