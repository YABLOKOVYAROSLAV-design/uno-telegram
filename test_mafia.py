"""Mafia in the club. Run with python -m unittest test_mafia."""
from contextlib import closing
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import json
import sqlite3
import tempfile

import bank
import club
import mafia
import sport

PS = ['1', '2', '3', '4', '5']


class Mafia(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.connect = lambda: sqlite3.connect(Path(tmp.name) / 'mafia.sqlite')
        self.now = 1_800_000_000.0
        clock = patch('time.time', side_effect=lambda: self.now); clock.start(); self.addCleanup(clock.stop)
        with closing(self.connect()) as db, db:
            club.schema(db); sport.schema(db); bank.schema(db)
            db.execute("CREATE TABLE rooms(key TEXT PRIMARY KEY,chat INTEGER UNIQUE,state TEXT NOT NULL)")
            db.execute("INSERT INTO rooms VALUES('room',-1,'{}')")

    def act(self, p, op='view', **extra):
        v = club.transact(self.connect, lambda raw: ('room', p, 'P' + p, ''), dict(auth='x', k='mafia', op=op, **extra))
        self.rev = v['rev']
        return v

    def start(self, roles=('maf', 'doc', 'com', 'civ', 'civ')):
        self.act('1')
        for p in PS: self.act(p, 'join', rev=self.rev)
        for p in PS: self.act(p, 'ready', rev=self.rev)
        with patch.object(mafia, 'deal', lambda n: list(roles)):
            return self.act('1', 'start', rev=self.rev)

    def messages(self):
        with closing(self.connect()) as db:
            return [t for t, in db.execute("SELECT text FROM club_messages WHERE game='mafia'")]

    def test_roles_are_secret(self):
        v = self.start()
        self.assertEqual((v['role'], v['team'], v['stage']), ('maf', ['1'], 'night'))
        town = self.act('4')
        self.assertEqual(town['role'], 'civ')
        self.assertNotIn('team', town)
        raw = json.dumps(town)
        self.assertNotIn('"maf"', raw)
        # Night moves only for the roles that have them.
        self.assertTrue(any(o.startswith('kill:') for o in self.act('1')['ops']))
        self.assertFalse(any(o.startswith(('kill:', 'heal:', 'check:')) for o in town['ops']))
        self.assertNotIn('kill:1', self.act('1')['ops'])

    def test_full_game_town_wins(self):
        self.start()
        self.act('1', 'kill:4', rev=self.rev)
        self.act('2', 'heal:4', rev=self.rev)
        v = self.act('3', 'check:1', rev=self.rev)
        # Doctor saved the target; commissar learned who the mafia is.
        self.assertEqual((v['stage'], v['dead'], v['checks']), ('day', [], {'1': True}))
        for p in ('2', '3', '4', '5'): self.act(p, 'lynch:1', rev=self.rev)
        v = self.act('1', 'skip', rev=self.rev)
        self.assertEqual((v['phase'], v['side'], sorted(v['winners'])), ('done', 'town', ['2', '3', '4', '5']))
        self.assertEqual(v['roles']['1'], 'maf')
        text = '\n'.join(self.messages())
        self.assertIn('доктор успел', text)
        self.assertIn('★ P2 · Доктор', text)
        with closing(self.connect()) as db:
            self.assertEqual(db.execute("SELECT wins FROM club_players WHERE game='mafia' AND uid='3'").fetchone()[0], 1)

    def test_mafia_wins_on_parity(self):
        self.start()
        self.act('1', 'kill:2', rev=self.rev); self.act('3', 'check:4', rev=self.rev)
        v = self.act('2', 'heal:3', rev=self.rev)
        self.assertEqual((v['dead'], v['reveal']), (['2'], {'2': 'doc'}))
        self.assertEqual(list(v['ops']), ['cancel'])  # the dead do not vote
        for p in ('1', '3', '4'): self.act(p, 'lynch:5', rev=self.rev)
        v = self.act('5', 'lynch:1', rev=self.rev)
        self.assertEqual((v['dead'], v['stage']), (['2', '5'], 'night'))
        # Night 2: 1 mafia vs 2 town after this kill, commissar has checked 4 already.
        self.assertNotIn('check:4', self.act('3')['ops'])
        self.act('1', 'kill:3', rev=self.rev)
        v = self.act('3', 'check:1', rev=self.rev)
        self.assertEqual((v['phase'], v['side']), ('done', 'maf'))

    def test_timer_closes_phases(self):
        v = self.start()
        self.assertEqual(v['left10'], mafia.NIGHT)
        self.act('1', 'kill:5', rev=self.rev)
        self.now += mafia.NIGHT + 1
        v = self.act('4')
        self.assertTrue(v.get('moved10'))
        self.assertEqual((v['stage'], v['dead'], v['left10']), ('day', ['5'], mafia.DAY))
        self.act('2', 'lynch:1', rev=self.rev)
        self.now += mafia.DAY + 1
        v = self.act('4')
        # One vote against three silent players: nobody is executed.
        self.assertEqual((v['stage'], v['dead']), ('night', ['5']))
        self.assertIn('никто не казнён', ' '.join(v['log']))

    def test_quiet_chat(self):
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO club_quiet VALUES(-1,'mafia')")
        self.start()
        self.act('1', 'kill:4', rev=self.rev); self.act('2', 'heal:5', rev=self.rev); self.act('3', 'check:2', rev=self.rev)
        self.assertEqual(self.messages(), [])

    def test_deal(self):
        for n, maf in ((4, 1), (5, 1), (7, 2), (10, 3)):
            r = mafia.deal(n)
            self.assertEqual((len(r), r.count('maf'), r.count('doc')), (n, maf, 1))
            self.assertEqual(r.count('com'), int(n >= 5))
