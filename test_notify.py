"""Per-game switches for results posted to the group. Run with python -m unittest test_notify."""
from contextlib import closing
from pathlib import Path
from unittest import TestCase
import json
import sqlite3
import tempfile

import bank
import club
import sport


class Notify(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.connect = lambda: sqlite3.connect(Path(tmp.name) / "notify.sqlite")
        with closing(self.connect()) as db, db:
            club.schema(db)
            sport.schema(db)
            bank.schema(db)
            db.execute("CREATE TABLE rooms(key TEXT PRIMARY KEY,chat INTEGER UNIQUE,state TEXT NOT NULL)")
            db.execute("INSERT INTO rooms VALUES('room',-1,?)", (json.dumps(dict(players=[], phase='lobby', names={})),))

    def toggle(self, game):
        return club.transact(self.connect, lambda raw: ('room', '1', 'Player 1', ''), dict(auth='x', k='home', op='quiet', game=game))['quiet']

    def finish_nard(self):
        s = dict(k='nard', ps=['1', '2'], names={'1': 'A', '2': 'B'}, winners=['1'], loser='2', rev=0, paid={'1': 0, '2': 0}, stake=0)
        with closing(self.connect()) as db, db:
            for q in s['ps']:
                club.account(db, -1, 'nard', q, s['names'][q])
            club.settle_club(db, -1, 'room', s)
            return db.execute("SELECT count(*) FROM club_messages WHERE game='nard'").fetchone()[0]

    def test_toggle(self):
        self.assertEqual(self.toggle('poker'), ['poker'])
        self.assertEqual(sorted(self.toggle('uno')), ['poker', 'uno'])
        self.assertEqual(self.toggle('poker'), ['uno'])
        self.assertRaises(ValueError, self.toggle, 'chess')

    def test_club_results(self):
        self.assertEqual(self.finish_nard(), 1)
        self.toggle('nard')
        self.assertEqual(self.finish_nard(), 1)
        self.toggle('nard')
        self.assertEqual(self.finish_nard(), 2)

    def test_sport(self):
        self.toggle('sport')
        with closing(self.connect()) as db, db:
            sport.notify(db, -1, 'payout', True)
            sport.notify(db, -1, 'live update')
            self.assertEqual([t for t, in db.execute("SELECT text FROM club_messages")], ['live update'])
