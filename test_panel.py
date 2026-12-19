"""Admin panel. Run with python -m unittest test_panel."""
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
import markets
import panel
import sport
from game import lobby

CHAT = -1


class Panel(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.connect = lambda: sqlite3.connect(Path(tmp.name) / 'panel.sqlite')
        env = patch.dict('os.environ', {'ADMIN_IDS': '7'})
        env.start()
        self.addCleanup(env.stop)
        with closing(self.connect()) as db, db:
            club.schema(db)
            sport.schema(db)
            markets.schema(db)
            bank.schema(db)
            panel.schema(db)
            db.execute('CREATE TABLE IF NOT EXISTS rooms(key TEXT PRIMARY KEY,chat INTEGER UNIQUE,state TEXT NOT NULL)')
            db.execute("INSERT INTO rooms VALUES('room',?,?)", (CHAT, json.dumps(dict(lobby(), players=['1'], names={'1': 'Вася'}))))
            for u, n in (('1', 'Вася'), ('2', 'Петя'), ('7', 'Админ')):
                bank.ensure(db, CHAT, u, n)
            bank.log(db, CHAT, '1', 0, 'award', 10000, 10000, 'Старт')
        self.n = 0
        self.wakes = []
        self.backups = []

    def call(self, op='view', actor='7', **body):
        self.n += 1
        return panel.handle(self.connect, ('room', actor, 'A', ''), dict(op=op, **body), lambda: dict(size=1, backup=None),
                            self.backups.append, lambda c, k: self.wakes.append((c, k)))

    def safe(self, u='1'):
        with closing(self.connect()) as db:
            return bank.first(db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', CHAT, u)

    def test_only_admins(self):
        with self.assertRaises(panel.Denied):
            self.call(actor='2')
        with self.assertRaises(panel.Denied):
            self.call('money', actor='2', u='2', amount=5000, nonce='x')
        self.assertEqual(self.safe('2'), 0)

    def test_overview(self):
        v = self.call()
        self.assertEqual({p['n']: p['safe'] for p in v['players']}, {'Вася': 10000, 'Петя': 0, 'Админ': 0})
        self.assertEqual(v['economy']['wallets'], 10000)
        self.assertEqual(v['economy']['chart'][-1]['v'], 10000)
        self.assertEqual(len(v['economy']['chart']), 30)
        self.assertIn('Уно', [t['title'] for t in v['tables']])
        self.assertTrue(any(n['k'] == 'poker' and n['on'] for n in v['service']['notify']))

    def _fund(self):
        with closing(self.connect()) as db:
            return bank.fund_total(db, CHAT)

    def test_give_take_and_undo(self):
        v = self.call('money', u='2', amount=5000, reason='Приз', nonce='a')
        self.assertEqual(v['player']['safe'], 5000)
        with self.assertRaisesRegex(ValueError, 'уже выполнено'):
            self.call('money', u='2', amount=5000, reason='Приз', nonce='a')
        with self.assertRaisesRegex(ValueError, 'только 5 000'):
            self.call('money', u='2', amount=-9000, nonce='b')
        self.call('money', u='2', amount=-2000, reason='Штраф', nonce='c')
        self.assertEqual(self.safe('2'), 3000)
        self.assertEqual(self._fund(), 2000)   # the fine goes to the club fund, the prize is not taken from it
        log = self.call()['service']['log']
        self.assertEqual([(x['action'], x['amount'], x['target']) for x in log], [('take', -2000, 'Петя'), ('give', 5000, 'Петя')])
        self.call('undo', id=log[0]['id'])  # the fine comes back
        self.assertEqual(self.safe('2'), 5000)
        self.assertEqual(self._fund(), 0)      # and leaves it again when the fine is undone
        with self.assertRaisesRegex(ValueError, 'Уже отменено'):
            self.call('undo', id=log[0]['id'])
        with closing(self.connect()) as db, db:
            bank.log(db, CHAT, '2', 0, 'casino', 4500, -4500, 'spent')
        with self.assertRaisesRegex(ValueError, 'Не отменить'):  # the prize was already spent
            self.call('undo', id=log[1]['id'])
        labels = [h['label'] for h in self.call('player', u='2')['player']['history']]
        self.assertIn('Админ · отмена: Штраф', labels)

    def test_text_command_is_logged_and_undoable(self):
        admin.run(self.connect, CHAT, '7', '/admin give 700 бонус', ('2', 'Петя'), None, 1)
        log = self.call()['service']['log']
        self.assertEqual((log[0]['action'], log[0]['amount'], log[0]['undo']), ('give', 700, True))
        self.call('undo', id=log[0]['id'])
        self.assertEqual(self.safe('2'), 0)

    def test_reset_refunds_and_wakes(self):
        with closing(self.connect()) as db, db:
            for q in ('1', '2'):
                bank.log(db, CHAT, q, 0, 'award', 1000, 1000, 'test')
                club.transfer(db, CHAT, 'poker', q, -500)
            s = dict(club.table('poker', 3), phase='game', ps=['1', '2'], names={'1': 'Вася', '2': 'Петя'}, stake=500)
            db.execute('INSERT INTO club_tables VALUES(?,?,?)', (CHAT, 'poker', json.dumps(s)))
        poker = next(t for t in self.call()['tables'] if t['k'] == 'poker')
        self.assertEqual((poker['pot'], poker['players']), (1000, ['Вася', 'Петя']))
        v = self.call('reset', game='poker')
        self.assertIn('Вася, Петя', v['done'])
        self.assertEqual((self.safe('1'), self.safe('2')), (11000, 1000))
        self.assertEqual(self.wakes, [(CHAT, 'poker')])
        self.assertEqual(v['service']['log'][0]['action'], 'reset')

    def test_economy_flow(self):
        with closing(self.connect()) as db, db:
            import time
            t = int(time.time())
            bank.log(db, CHAT, '1', t, 'casino', 1000, -1000, 'Казино · Слоты · итог -1000')
            bank.log(db, CHAT, '1', t, 'award', 1000, 1000, 'Бонус дня')
        e = self.call()['economy']
        flow = {f['k']: f['net'] for f in e['flow']}
        self.assertEqual((flow['casino'], flow['bonus']), (-1000, 1000))
        self.assertEqual(e['casino'], 1000)  # the club is up 1000 in the casino

    def test_notify_announce_backup(self):
        self.call('notify', game='poker', on=False)
        with closing(self.connect()) as db:
            self.assertEqual(club.muted(db, CHAT), ['poker'])
        self.call('announce', text='Турнир в пятницу')
        with closing(self.connect()) as db:
            self.assertEqual(db.execute('SELECT game,text FROM club_messages').fetchall(), [('home', 'P28  /  Объявление\nТурнир в пятницу')])
        self.call('backup')
        self.assertEqual(self.backups, ['7'])
        self.assertEqual([x['action'] for x in self.call()['service']['log']], ['backup', 'announce', 'notify'])

    def test_club_shows_admin_tile_only_to_admins(self):
        self.assertTrue(club.is_admin('7'))
        self.assertFalse(club.is_admin('1'))
