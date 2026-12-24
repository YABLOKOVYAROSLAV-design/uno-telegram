"""Admin commands. Run with python -m unittest test_admin."""
from contextlib import closing
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import json
import sqlite3
import tempfile

import admin
import bank
import club
import sport
from game import lobby

CHAT = -1


class Admin(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.connect = lambda: sqlite3.connect(Path(tmp.name) / "admin.sqlite")
        env = patch.dict('os.environ', {'ADMIN_IDS': '7, 8'})
        env.start()
        self.addCleanup(env.stop)
        with closing(self.connect()) as db, db:
            club.schema(db)
            sport.schema(db)
            bank.schema(db)
            db.execute("CREATE TABLE rooms(key TEXT PRIMARY KEY,chat INTEGER UNIQUE,state TEXT NOT NULL)")
            state = dict(lobby(), phase='play', players=['1', '2'], rev=5)
            db.execute("INSERT INTO rooms VALUES('room',?,?)", (CHAT, json.dumps(state)))
        self.msg = 0

    def cmd(self, text, actor='7', target=('1', 'Вася'), message_id=None):
        self.msg += 1
        return admin.run(self.connect, CHAT, actor, text, target, None, message_id or self.msg)

    def safe(self, u='1'):
        with closing(self.connect()) as db:
            return bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', CHAT, u)

    def test_only_admins(self):
        self.assertIn('только для админов', self.cmd('/admin give 100', actor='9'))
        self.assertEqual(self.safe(), 0)
        self.assertIn('9', self.cmd('/admin id', actor='9'))

    def test_give_take_once(self):
        self.cmd('/admin give 5000 приз', message_id=42)
        self.assertEqual(self.cmd('/admin give 5000 приз', message_id=42), 'Эта команда уже выполнена')
        self.assertEqual(self.safe(), 5000)
        self.cmd('/admin take 2000')
        self.assertEqual(self.safe(), 3000)
        self.assertIn('недостаточно', self.cmd('/admin take 9000'))
        self.assertEqual(self.safe(), 3000)
        with closing(self.connect()) as db:
            self.assertEqual(bank.fund_total(db, CHAT), 0)      # a take burns, it never tops up the fund
        self.assertIn('Ответьте', self.cmd('/admin give 10', target=None))
        self.assertIn('сумму', self.cmd('/admin give -10'))

    def test_chips_retired(self):
        self.assertIn('/admin give', self.cmd('/admin chips poker 500'))

    def test_balance(self):
        self.cmd('/admin give 3000')
        text = self.cmd('/admin balance')
        self.assertIn('Кошелёк · 3 000 ₽', text)
        self.assertIn('Фрибет недели · 100 000 ₽', text)

    def test_reset_refunds(self):
        with closing(self.connect()) as db, db:
            for q in ('1', '2'):
                bank.ensure(db, CHAT, q, q)
                bank.log(db, CHAT, q, 0, 'award', 10000, 10000, 'test')
                club.account(db, CHAT, 'durak', q, q)
                club.transfer(db, CHAT, 'durak', q, -100)
            s = dict(club.table('durak', 9), phase='game', ps=['1', '2'], names={'1': 'A', '2': 'B'}, stake=100, tour=False)
            db.execute('INSERT INTO club_tables VALUES(?,?,?)', (CHAT, 'durak', json.dumps(s)))
        self.assertIn('A, B', self.cmd('/admin reset durak'))
        with closing(self.connect()) as db:
            self.assertEqual(club.wallet(db, CHAT, 'durak', '1')[0], 10000)
            s = json.loads(db.execute("SELECT body FROM club_tables WHERE game='durak'").fetchone()[0])
            self.assertEqual((s['phase'], s['ps'], s['rev']), ('lobby', [], 10))
        self.assertIn('Уно сброшен', self.cmd('/admin reset uno'))
        with closing(self.connect()) as db:
            s = json.loads(db.execute('SELECT state FROM rooms').fetchone()[0])
            self.assertEqual((s['phase'], s['players'], s['rev']), ('lobby', [], 6))

    def test_notify(self):
        self.assertIn('выключены', self.cmd('/admin notify poker off'))
        self.assertIn('Покер · выкл', self.cmd('/admin notify'))
        self.cmd('/admin notify poker on')
        with closing(self.connect()) as db:
            self.assertEqual(club.muted(db, CHAT), [])


class Snapshot(TestCase):
    def test_backup_is_checked_gzipped_copy(self):
        import gzip
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        connect = lambda: sqlite3.connect(base / 'live.sqlite')
        with closing(connect()) as db, db:
            db.execute('CREATE TABLE t(x)')
            db.execute("INSERT INTO t VALUES('сейф')")
        path, size = admin.snapshot(connect, base / 'out')
        self.assertTrue(path.name.endswith('.sqlite.gz'))
        self.assertGreater(size, 0)
        (base / 'back.sqlite').write_bytes(gzip.decompress(path.read_bytes()))
        with closing(sqlite3.connect(base / 'back.sqlite')) as db:
            self.assertEqual(db.execute('SELECT x FROM t').fetchall(), [('сейф',)])
        self.assertEqual([p.name for p in (base / 'out').iterdir()], [path.name])  # the raw copy is removed


class Weekly(TestCase):
    def setUp(self):
        env = patch.dict('os.environ', {'ADMIN_IDS': '7, 8'})
        env.start()
        self.addCleanup(env.stop)

    def test_monday_after_the_hour_then_once_a_week(self):
        from datetime import datetime
        mon4, mon5 = datetime(2026, 12, 14, 4), datetime(2026, 12, 14, 5)
        self.assertEqual(admin.weekly_due({}, mon4, 5), [])
        self.assertEqual(admin.weekly_due({}, mon5, 5), ['7', '8'])
        state = {}
        for u in ('7', '8'):
            admin.weekly_mark(state, admin.week_of(mon5), u, True)
        self.assertEqual(admin.weekly_due(state, datetime(2026, 12, 20, 23), 5), [])  # Sunday, same week
        self.assertEqual(admin.weekly_due(state, datetime(2026, 12, 21, 6), 5), ['7', '8'])
        # A server that was down on Monday catches up later that week.
        self.assertEqual(admin.weekly_due({}, datetime(2026, 12, 17, 1), 5), ['7', '8'])

    def test_failed_dm_is_retried_a_few_times(self):
        from datetime import datetime
        now = datetime(2026, 12, 14, 6)
        state = {}
        for _ in range(admin.TRIES - 1):
            admin.weekly_mark(state, admin.week_of(now), '8', False)
            self.assertIn('8', admin.weekly_due(state, now, 5))
        admin.weekly_mark(state, admin.week_of(now), '8', False)
        self.assertNotIn('8', admin.weekly_due(state, now, 5))

    def test_hour_setting(self):
        from datetime import datetime
        with patch.dict('os.environ', {'BACKUP_HOUR': 'off'}):
            self.assertIsNone(admin.backup_hour())
            self.assertEqual(admin.weekly_due({}, datetime(2026, 12, 14, 12), admin.backup_hour()), [])
        with patch.dict('os.environ', {'BACKUP_HOUR': '3'}):
            self.assertEqual(admin.backup_hour(), 3)
        with patch.dict('os.environ', {'BACKUP_HOUR': '99'}):
            self.assertEqual(admin.backup_hour(), 5)
