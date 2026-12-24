"""Group membership check for the Mini App (audit of 24.12.2026): only members of the room's group get in."""
import json
import tempfile
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import bank
import game
import server

C = -100777


class Membership(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        override = patch.object(server, 'DB', str(Path(temp.name) / 'game.sqlite'))
        override.start()
        self.addCleanup(override.stop)
        server.setup()
        with closing(server.connect()) as db, db:
            db.execute("INSERT INTO rooms VALUES('room',?,?)", (C, json.dumps(game.lobby())))
            db.execute("INSERT INTO rooms VALUES('dm',42,?)", (json.dumps(game.lobby()),))
            bank.ensure(db, C, '7', 'Старый игрок')
        server.members.clear()
        self.addCleanup(server.members.clear)
        self.calls = []
        self.answer = dict(status='member')

    def telegram(self, method, data, timeout=40):
        self.calls.append((method, data, timeout))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def auth(self, uid, key='room'):
        with patch.object(server, 'signed', lambda raw: (key, uid, 'User', '')), \
             patch.object(server, 'telegram', self.telegram):
            return server.auth('signed data')

    def assertOut(self, uid, key='room'):
        with self.assertRaisesRegex(ValueError, 'только участникам группы'):
            self.auth(uid, key)

    def test_member_gets_in_and_is_cached(self):
        for status in ('member', 'administrator', 'creator'):
            server.members.clear()
            self.answer = dict(status=status)
            self.assertEqual(self.auth('5')[:2], ('room', '5'))
        self.auth('5')
        self.assertEqual(len(self.calls), 3)            # the last call came from the cache
        self.assertEqual(self.calls[0][:2], ('getChatMember', {'chat_id': C, 'user_id': 5}))
        self.assertEqual(self.calls[0][2], 5)           # short timeout, not the 40 s of long calls

    def test_outsiders_are_refused(self):
        for answer in (dict(status='left'), dict(status='kicked'), dict(status='restricted', is_member=False)):
            server.members.clear()
            self.answer = answer
            self.assertOut('5')
        server.members.clear()
        self.answer = dict(status='restricted', is_member=True)
        self.assertEqual(self.auth('5')[1], '5')

    def test_user_telegram_does_not_know(self):
        self.answer = HTTPError('url', 400, 'Bad Request: user not found', {}, BytesIO())
        self.assertOut('5')

    def test_outsider_can_join_and_come_back_soon(self):
        self.answer = dict(status='left')
        with patch('time.time', return_value=1_000_000):
            self.assertOut('5')
            self.answer = dict(status='member')
            self.assertOut('5')                         # cached for a minute
        with patch('time.time', return_value=1_000_000 + server.OUTSIDER_TTL + 1):
            self.assertEqual(self.auth('5')[1], '5')

    def test_outage_lets_known_players_in_only(self):
        self.answer = URLError('timeout')
        self.assertEqual(self.auth('7')[1], '7')        # has a wallet in this club
        self.assertOut('5')                             # a stranger waits until Telegram answers
        self.answer = HTTPError('url', 502, 'Bad Gateway', {}, BytesIO())
        server.members.clear()
        self.assertEqual(self.auth('7')[1], '7')

    def test_private_chat_is_its_own_user(self):
        self.assertEqual(self.auth('42', 'dm')[1], '42')
        self.assertOut('5', 'dm')
        self.assertEqual(self.calls, [])

    def view(self, uid):
        with patch.object(server, 'signed', lambda raw: ('room', uid, 'Игрок ' + uid, '')), \
             patch.object(server, 'telegram', self.telegram), \
             patch.object(server, 'wake_views', lambda key: None):
            return server.api(dict(auth='x', op='view'))

    def test_no_wallet_or_start_money_for_outsiders(self):
        with closing(server.connect()) as db, db:
            db.execute('INSERT INTO economy37(c,started,last_week) VALUES(?,1,?)', (C, bank.week(1)))
        self.answer = dict(status='left')
        with self.assertRaisesRegex(ValueError, 'только участникам группы'):
            self.view('5')
        self.answer = dict(status='member')
        self.view('6')
        with closing(server.connect()) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM b11_user WHERE c=? AND u='5'", (C,)).fetchone())
            start = db.execute("SELECT safe FROM b11_user WHERE c=? AND u='6'", (C,)).fetchone()[0]
        self.assertGreaterEqual(start, 200_000)         # a member still gets the start capital


if __name__ == '__main__':
    unittest.main()
