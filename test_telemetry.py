"""Anonymous usage events (telemetry.py). Run with python -m unittest test_telemetry."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
import asyncio
import hashlib
import hmac
import json
import os
import tempfile
import threading
import time
import unittest

from aiohttp.test_utils import TestClient, TestServer

import bank
import club
import game
import server
import telemetry

C = -1009988776655
NAME, NICK, PHOTO = 'Секретное Имя', 'secret_nick', 'https://t.me/i/userpic/secret.jpg'
UID = 7001234567


def init_data(uid=UID, start='roomkey_p28_home'):
    pairs = dict(auth_date=str(int(time.time())), start_param=start,
                 user=json.dumps(dict(id=uid, first_name=NAME, username=NICK, photo_url=PHOTO)))
    secret = hmac.digest(b'WebAppData', server.TOKEN.encode(), 'sha256')
    text = '\n'.join(f'{k}={v}' for k, v in sorted(pairs.items()))
    return urlencode(dict(pairs, hash=hmac.new(secret, text.encode(), hashlib.sha256).hexdigest()))


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for target, name, value in ((server, 'DB', str(Path(temp.name) / 'game.sqlite')), (server, 'TOKEN', '1:test')):
            override = patch.object(target, name, value)
            override.start()
            self.addCleanup(override.stop)
        server.setup()
        with closing(server.connect()) as db, db:
            db.execute("INSERT INTO rooms VALUES('roomkey',?,?)", (C, json.dumps(game.lobby())))
            bank.ensure(db, C, str(UID), NAME)
        server.members.clear()
        self.addCleanup(server.members.clear)
        self.sent = []
        self.t = telemetry.Telemetry(server.connect, server.signed, self.sent.append)

    def ask(self, path, status=200, at=None, uid=UID, start='roomkey_p28_home', **body):
        self.t.handle((at or time.time(), path, json.dumps(dict(auth=init_data(uid, start), **body)).encode(), status))

    def events(self):
        out = [(e['event'], {k: v for k, v in e['properties'].items() if k not in ('club', '$lib', '$geoip_disable')}) for e in self.t.out]
        self.t.out.clear()
        return out


class Events(Base):
    def test_visit_sections_and_funnel(self):
        for _ in range(5):
            self.ask('/table', k='home', op='view')          # polling does not multiply events
        self.assertEqual(self.events(), [('app_opened', dict(entry='home', newcomer=False)), ('section_opened', dict(section='home'))])
        self.ask('/table', k='durak', op='view')
        self.ask('/table', k='durak', op='join')
        self.ask('/table', k='durak', op='start')
        self.ask('/table', k='durak', op='atk:6♠')            # single moves are not tracked
        self.ask('/table', k='home', op='view')
        self.assertEqual(self.events(), [('section_opened', dict(section='durak')), ('table_joined', dict(game='durak')),
                                         ('match_started', dict(game='durak'))])

    def test_new_visit_after_half_an_hour(self):
        now = time.time()
        for at in (now, now + 1700, now + 3400):
            self.ask('/table', k='home', at=at)
        self.assertEqual(len(self.events()), 2)
        self.ask('/api', op='view', at=now + 3400 + 1801, start='roomkey')
        self.assertEqual(self.events(), [('app_opened', dict(entry='uno', newcomer=False)), ('section_opened', dict(section='uno'))])

    def test_newcomer(self):
        with closing(server.connect()) as db, db:
            db.execute('INSERT INTO members37 VALUES(?,?,?)', (C, str(UID), int(time.time()) - 60))
        self.ask('/table', k='home')
        self.assertTrue(self.events()[0][1]['newcomer'])

    def test_money_and_season(self):
        self.ask('/table', k='home')
        self.events()
        self.ask('/bank-api', op='arcade', action='slots', arg=500, nonce='a' * 12)
        self.ask('/bank-api', op='arcade', action='slots', arg=500, nonce='a' * 12)     # resent after a lost answer
        self.ask('/bank-api', op='save', n=100, nonce='b' * 12)
        self.ask('/sport-api', view='ticker', ids=[1])
        self.ask('/sport-api', match=5, tab='base')
        self.ask('/sport-api', picks=[{'id': 1}, {'id': 2}], stake=1000, k=2, nonce='c' * 12)
        self.ask('/markets-api', op='bet', kind='own', stake=300, side=0, nonce='d' * 12)
        self.ask('/stocks-api', op='order', side='buy', code='SBER')
        self.ask('/business-api', op='govBid', requestId='e' * 12)
        self.ask('/table', k='home', op='season', act='open')
        self.ask('/table', k='home', op='duel', act='challenge', to='42')
        s = lambda x: ('section_opened', dict(section=x))
        self.assertEqual(self.events(), [
            s('casino'), ('casino_played', dict(game='slots', stake=500)),
            s('bank'), ('economy_action', dict(section='bank', action='save')),
            s('sport'), ('sport_bet_placed', dict(picks=2, stake=1000)),
            s('markets'), ('market_bet_placed', dict(market='own', stake=300)),
            s('stocks'), ('stock_order_placed', dict(side='buy')),
            s('business'), ('economy_action', dict(section='business', action='govBid')),
            s('season'), ('season_action', dict(action='open')),
            ('duel_action', dict(action='challenge'))])

    def test_refused_actions_only_for_players_inside(self):
        self.ask('/table', status=400, k='durak', op='join')
        self.assertEqual(self.events(), [])
        self.ask('/table', k='home')
        self.events()
        self.ask('/table', status=400, k='durak', op='join')
        self.ask('/business-api', status=400, op='buy')
        self.ask('/table', status=400, k='home')
        self.assertEqual(self.events(), [('action_refused', dict(section='durak', action='table_joined')),
                                         ('action_refused', dict(section='business', action='buy'))])

    def test_real_finished_match_is_sent_once(self):
        with closing(server.connect()) as db, db:
            for u in '12':
                bank.ensure(db, C, u, 'Игрок ' + u)
            db.execute('UPDATE b11_user SET safe=100000')
        def play(u, op, **kw):
            with patch.object(club.tourney, 'open_now', lambda *a: False):
                view = club.transact(server.connect, lambda raw: ('roomkey', u, 'Игрок ' + u, ''), dict(k='21', op='view', auth='x'))
                return club.transact(server.connect, lambda raw: ('roomkey', u, 'Игрок ' + u, ''), dict(k='21', op=op, rev=view['rev'], day=view['day'], auth='x', **kw))
        for op in ('join', 'ready'):
            for u in '12':
                play(u, op)
        play('1', 'start')
        for _ in range(4):
            for u in '12':
                try:
                    play(u, 'stand')
                except ValueError:
                    pass
        self.t.scan(time.time())
        self.t.scan(time.time())
        sent = list(self.t.out)
        self.assertEqual([e['event'] for e in sent], ['match_finished'] * 2)
        p = sent[0]['properties']
        self.assertEqual((p['game'], p['players'], p['tournament'], type(p['won'])), ('21', 2, False, bool))
        self.assertGreater(p['stake'], 0)
        self.assertEqual(len({e['distinct_id'] for e in sent}), 2)
        # A tournament match is missing from the wallet statistics.
        with closing(server.connect()) as db, db:
            db.execute("INSERT INTO album VALUES(?,?,?,?)", (C, 900, '2026-12-25', json.dumps(dict(names={'1': 'А', '2': 'Б'}, places=['2', '1'], winners=[]))))
            db.execute("INSERT INTO season_duel(c,a,b,stake,status,winner,done) VALUES(?,'1','2',5000,'done','1',?)", (C, int(time.time())))
        self.t.out.clear()
        self.t.scan(time.time())
        self.assertEqual(self.events(), [('match_finished', dict(game=g, players=2, won=w, tournament=t, **s)) for g, w, t, s in
                                         (('uno', False, True, {}), ('uno', True, True, {}), ('duel', True, False, dict(stake=5000)), ('duel', False, False, dict(stake=5000)))])
        self.assertEqual(telemetry.Telemetry(server.connect, server.signed, None).archive, self.t.archive)   # a restart sends no history


class Privacy(Base):
    def test_nothing_personal_leaves(self):
        auth = init_data()
        for path in telemetry.PATHS:
            for op in ('view', 'join', 'start', 'buy', 'bet', 'order', 'arcade', 'shop', NAME, 'kick:' + str(UID)):
                for status in (200, 400):
                    self.ask(path, status=status, op=op, k='durak', action=NAME, kind=NAME, side=NAME, to=str(UID), text='привет, ' + NAME,
                             question=NAME, name=NAME, arg=str(UID), stake=NICK, act=NAME)
        self.t.finished(C, 'uno', [str(UID)], [], time.time(), False)
        self.t.scanned = time.time()
        while self.t.out:
            self.t.flushed = 0
            self.t.flush(time.time())
        wire = json.dumps(self.sent, ensure_ascii=False)
        self.assertGreater(len(wire), 1000)
        for secret in (NAME, NICK, PHOTO, str(UID), str(C), str(abs(C)), 'roomkey', auth, 'hash=', server.TOKEN, 'привет', self.t.salt.decode()):
            self.assertNotIn(secret, wire)
        allowed = {'club', '$lib', '$geoip_disable', 'entry', 'newcomer', 'section', 'action', 'game', 'players', 'won', 'tournament', 'stake',
                   'picks', 'market', 'side'}
        for e in sum(self.sent, []):
            self.assertLessEqual(set(e['properties']), allowed)
            self.assertEqual(set(e), {'event', 'distinct_id', 'uuid', 'properties', 'timestamp'})

    def test_id_is_stable_here_and_different_elsewhere(self):
        again = telemetry.Telemetry(server.connect, server.signed, None)
        self.assertEqual(again.alias('player', '1'), self.t.alias('player', '1'))
        again.salt = b'another database'
        self.assertNotEqual(again.alias('player', '1'), self.t.alias('player', '1'))
        self.assertNotEqual(self.t.alias('player', '1'), self.t.alias('club', '1'))

    def test_forged_signature_is_ignored(self):
        with self.assertRaises(ValueError):
            self.t.handle((time.time(), '/table', json.dumps(dict(auth=init_data() + '0', k='home')).encode(), 200))
        self.assertFalse(self.t.out)


class Outage(Base):
    def fill(self, n):
        for i in range(n):
            self.t.emit('app_opened', C, str(i), time.time())

    def test_failed_batch_is_kept_and_retried_later(self):
        calls = []
        def broken(events):
            calls.append(len(events))
            raise URLError('down')
        self.t.send = broken
        self.fill(150)
        ids = [e['uuid'] for e in self.t.out]
        now = time.time()
        self.t.flush(now)
        self.t.flush(now + 1)                                   # waits before the next try
        self.assertEqual(calls, [100])
        self.assertEqual([e['uuid'] for e in self.t.out], ids)
        self.t.send = self.sent.append
        self.t.flush(now + 400)
        self.t.flush(now + 410)
        self.assertEqual([e['uuid'] for b in self.sent for e in b], ids)
        self.assertEqual(self.t.failures, 0)

    def test_rejected_batch_is_dropped_and_memory_is_bounded(self):
        def refuse(events):
            raise HTTPError('url', 400, 'bad', {}, None)
        self.t.send = refuse
        self.fill(10)
        self.t.flush(time.time())
        self.assertEqual(len(self.t.out), 0)
        self.fill(telemetry.OUT_MAX + 50)
        self.assertEqual(len(self.t.out), telemetry.OUT_MAX)
        for _ in range(telemetry.QUEUE_MAX + 50):
            self.t.note('/table', b'{}')
        self.assertEqual(self.t.inbox.qsize(), telemetry.QUEUE_MAX)

    def test_worker_survives_garbage(self):
        for raw in (b'', b'[]', b'{', b'{"auth":5}', b'\xff', None, dict(auth=None)):
            self.t.note('/table', raw)
        self.t.note('/table', json.dumps(dict(auth=init_data(), k=['home'], op={'x': 1})).encode())
        while self.t.step(wait=0):
            pass
        self.t.note('/table', json.dumps(dict(auth=init_data(), k='home')).encode())
        self.t.step(wait=0)
        self.assertIn('section_opened', [e['event'] for e in self.t.out] + [e['event'] for b in self.sent for e in b])


class Live(unittest.IsolatedAsyncioTestCase):
    """The real server with a PostHog that never answers."""
    setUp = Base.setUp

    async def test_hanging_posthog_does_not_slow_requests(self):
        release, stuck = threading.Event(), threading.Event()
        def hang(events):
            stuck.set()
            release.wait(30)
        self.addCleanup(release.set)
        self.t.send = hang
        async with TestClient(TestServer(server.app())) as web_client:
            async def view():
                r = await web_client.post('/table', json=dict(auth=init_data(), k='home', op='view'))
                return r.status, await r.json()
            plain = await view()
            with patch.object(telemetry, 'client', self.t):
                threading.Thread(target=lambda: [self.t.step(0.05) for _ in range(4)], daemon=True).start()
                await view()
                for _ in range(100):
                    if stuck.is_set():
                        break
                    await asyncio.sleep(0.05)
                self.assertTrue(stuck.is_set())
                begin = time.monotonic()
                for _ in range(10):
                    status, body = await view()
                self.assertLess(time.monotonic() - begin, 5)      # one hung request would take 30 s
                self.assertEqual((status, set(body)), (plain[0], set(plain[1])))
                self.assertEqual(status, 200)

    async def test_broken_telemetry_does_not_break_requests(self):
        class Broken:
            def note(self, *a):
                raise RuntimeError
        async with TestClient(TestServer(server.app())) as web_client:
            with patch.object(telemetry, 'client', Broken()):
                r = await web_client.post('/table', json=dict(auth=init_data(), k='home', op='view'))
                self.assertEqual(r.status, 200)
                r = await web_client.post('/table', data=b'nonsense')
                self.assertEqual(r.status, 400)

    async def test_uno_over_websocket_is_counted(self):
        async with TestClient(TestServer(server.app())) as web_client:
            with patch.object(telemetry, 'client', self.t):
                ws = await web_client.ws_connect('/live')
                await ws.send_str(init_data(start='roomkey'))
                view = await (await web_client.post('/api', json=dict(auth=init_data(start='roomkey'), op='view'))).json()
                await ws.send_json(dict(id=1, args=dict(op='join', rev=view['rev'])))
                while (await ws.receive_json())['kind'] != 'reply':
                    pass
                await ws.close()
        while not self.t.inbox.empty():
            self.t.handle(self.t.inbox.get())
        self.assertEqual([e['event'] for e in self.t.out], ['app_opened', 'section_opened', 'table_joined'])


class Start(Base):
    def test_switches_and_failures(self):
        self.assertIsNone(telemetry.client)                       # importing the server never turns it on
        with patch.object(telemetry, 'client', None), patch.object(telemetry.threading, 'Thread') as thread:
            for off in ('off', '', 'phx_personal_key'):           # a personal key is refused as well
                with patch.dict(os.environ, POSTHOG_KEY=off):
                    telemetry.start(server.connect, server.signed)
                self.assertIsNone(telemetry.client)
            def no_db():
                raise OSError
            telemetry.start(no_db, server.signed)
            self.assertIsNone(telemetry.client)
            thread.assert_not_called()
            telemetry.start(server.connect, server.signed)
            self.assertIsNotNone(telemetry.client)
        telemetry.note('/table', b'{}')                           # off again: nothing happens


if __name__ == '__main__':
    unittest.main()
