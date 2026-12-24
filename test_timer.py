"""Turn timer in club games. Run with python -m unittest test_timer."""
from contextlib import closing
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import json
import sqlite3
import tempfile

import bank
import club
import sport


class Timer(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.connect = lambda: sqlite3.connect(Path(tmp.name) / "timer.sqlite")
        self.now = 1_800_000_000.0
        clock = patch('time.time', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        with closing(self.connect()) as db, db:
            club.schema(db); sport.schema(db); bank.schema(db)
            db.execute("CREATE TABLE rooms(key TEXT PRIMARY KEY,chat INTEGER UNIQUE,state TEXT NOT NULL)")
            db.execute("INSERT INTO rooms VALUES('room',-1,'{}')")
            for p in ('1', '2', '3'):
                bank.ensure(db, -1, p, 'P' + p)
                bank.log(db, -1, p, 0, 'award', 50000, 50000, 'test')

    def act(self, k, p, op='view', **extra):
        v = club.transact(self.connect, lambda raw: ('room', p, 'P' + p, ''), dict(auth='x', k=k, op=op, **extra))
        if op != 'view':
            self.rev = v['rev']
        return v

    def start(self, k, **config):
        self.rev = self.act(k, '1')['rev']
        for p in ('1', '2'):
            self.act(k, p, 'join', rev=self.rev)
        for field, n in config.items():
            self.act(k, '1', 'config10', rev=self.rev, field=field, n=n)
        for p in ('1', '2'):
            self.act(k, p, 'ready', rev=self.rev)
        return self.act(k, '1', 'start', rev=self.rev)

    def test_high_stake(self):
        """Durak takes stakes up to 50 000, poker up to 100 000; the fee leaves the wallet at start."""
        self.assertEqual(club.stakes('durak')[-1], 50000)
        self.assertEqual(club.stakes('poker')[-1], 100000)
        self.rev = self.act('durak', '1')['rev']
        self.act('durak', '1', 'join', rev=self.rev)
        v = self.act('durak', '1', 'stake', rev=self.rev, n=50000)
        self.assertEqual(v['stake'], 50000)
        self.act('durak', '2', 'join', rev=self.rev)
        for p in ('1', '2'):
            self.act('durak', p, 'ready', rev=self.rev)
        self.act('durak', '1', 'start', rev=self.rev)
        with closing(self.connect()) as db:
            self.assertEqual(db.execute("SELECT safe FROM b11_user WHERE c=-1 AND u='1'").fetchone()[0], 0)

    def test_poker_checks_or_folds(self):
        v = self.start('poker')
        idle = v['actor']
        self.assertEqual(v['left10'], 60)
        self.now += 30
        other = '2' if idle == '1' else '1'
        v = self.act('poker', other)
        self.assertEqual((v['actor'], v['left10']), (idle, 30))
        self.now += 31
        v = self.act('poker', other)
        self.assertTrue(v.get('moved10'))
        # Pre-flop the first player must call the blind, so the safe move is to fold.
        self.assertEqual(v['phase'], 'done')
        self.assertIn('время хода вышло', ' '.join(v['log']))

    def test_21_stands(self):
        v = self.start('21')
        first = v['actor']
        self.now += 61
        v = self.act('21', '2' if first == '1' else '1')
        self.assertTrue(v.get('moved10'))
        self.assertNotEqual(v.get('actor'), first)

    def test_durak_defender_takes(self):
        v = self.start('durak')
        mover = v['actor']
        ops = self.act('durak', mover)['ops']
        card = next(o for o in ops if o.startswith('atk:'))
        v = self.act('durak', mover, card, rev=self.rev)
        defender = v['actor']
        self.assertNotEqual(defender, mover)
        self.now += 61
        v = self.act('durak', mover)
        self.assertTrue(v.get('moved10'))
        after = v['log'][v['log'].index('P' + defender + ' · время хода вышло') + 1]
        self.assertTrue(after.startswith(('P' + defender + ' берёт', 'P' + defender + ' забирает')), after)
        # Whoever moves next gets a fresh clock.
        self.assertEqual(v['left10'], 60)

    def test_timer_off(self):
        # Only a table without wallet buy-ins can switch the clock off.
        self.rev = self.act('poker', '1')['rev']
        self.act('poker', '1', 'join', rev=self.rev)
        with self.assertRaisesRegex(ValueError, 'таймер хода нужен'):
            self.act('poker', '1', 'config10', rev=self.rev, field='timer10', n=0)
        v = self.start('nard', timer10=0)
        self.assertNotIn('left10', v)
        self.now += 1000
        v = self.act('nard', '1')
        self.assertFalse(v.get('moved10'))
        self.assertEqual(v['phase'], 'game')

    def test_choice_kept_on_rematch(self):
        self.start('21', timer10=30)
        with closing(self.connect()) as db:
            s = json.loads(db.execute("SELECT body FROM club_tables WHERE game='21'").fetchone()[0])
        self.assertEqual(club.limit10(s), 30)
