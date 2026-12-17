"""Coupon confirmation against fresh SStats prices. Run with python -m unittest test_place."""
from contextlib import closing
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest import mock
import sqlite3
import tempfile
import time

import bank
import club
import sport


def match(eid, price, t):
    return dict(id=eid, l=39, t=t, h='A%d' % eid, a='B%d' % eid, s='NotStarted', score=[None, None], sec=0,
                seen=time.time(), updated=time.time(), o={8250: price})


class Place(IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.connect = lambda: sqlite3.connect(Path(tmp.name) / 'place.sqlite')
        with closing(self.connect()) as db, db:
            club.schema(db); sport.schema(db); bank.schema(db)
        now = time.time(); start = int(min(now + 3600, sport.week(now) + 604000))
        self.events = {i: match(i, 2.0, start) for i in (11, 12, 13)}
        self.fresh = {i: dict(x, o=dict(x['o'])) for i, x in self.events.items()}
        self.saved = sport.feed.events
        sport.feed.events = self.events
        self.addCleanup(setattr, sport.feed, 'events', self.saved)
        for name, value in (('balance', lambda *a: 10 ** 9),):
            p = mock.patch.object(sport, name, value); p.start(); self.addCleanup(p.stop)
        for name, value in (('weekly', lambda *a: 10 ** 9), ('collect', lambda *a: None), ('fund', lambda *a: None)):
            p = mock.patch.object(bank, name, value); p.start(); self.addCleanup(p.stop)
        self.calls = 0

        async def one(i, urgent=False):
            self.calls += 1
            x = self.fresh.get(i)
            if x is None: return None
            sport.feed.events[i] = dict(x, o=dict(x['o']))
            return sport.feed.events[i]
        p = mock.patch.object(sport.feed, 'one', one); p.start(); self.addCleanup(p.stop)

    def coupon(self, ids, nonce='abcdefghijkl'):
        picks = [dict(id=i, mid=8250, t=self.events[i]['t'], s='NotStarted', score=[None, None], price=2.0) for i in ids]
        return dict(nonce=nonce, picks=picks, k=len(ids), stake=1000, fromSafe=0)

    async def test_express_with_unchanged_prices(self):
        coupon = self.coupon([11, 12, 13])
        self.assertTrue(await sport.place(self.connect, -1, '1', coupon))

    async def test_higher_price_is_accepted(self):
        coupon = self.coupon([11, 12])
        self.fresh[12]['o'][8250] = 2.3
        await sport.place(self.connect, -1, '1', coupon)
        with closing(self.connect()) as db:
            legs = db.execute('SELECT legs FROM sp_slip').fetchone()[0]
        self.assertIn('2.3', legs)

    async def test_lower_price_returns_changes(self):
        coupon = self.coupon([11, 12, 13])
        self.fresh[13]['o'][8250] = 1.8
        del self.fresh[12]['o'][8250]
        with self.assertRaises(sport.Reject) as e:
            await sport.place(self.connect, -1, '1', coupon)
        self.assertEqual(sorted(e.exception.extra['changes'], key=lambda c: c['id']),
                         [dict(id=12, mid=8250, price=None), dict(id=13, mid=8250, price=1.8)])
        with closing(self.connect()) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM sp_slip').fetchone()[0], 0)
        # The player confirms the new price: the same coupon now goes through.
        coupon['picks'] = [p for p in coupon['picks'] if p['id'] != 12]; coupon['k'] = 2
        coupon['picks'][1]['price'] = 1.8
        self.assertTrue(await sport.place(self.connect, -1, '1', coupon))

    async def test_silent_api_names_the_match(self):
        coupon = self.coupon([11, 12])
        del self.fresh[12]
        with self.assertRaises(sport.Reject) as e:
            await sport.place(self.connect, -1, '1', coupon)
        self.assertIn('A12 — B12', str(e.exception))
        self.assertEqual(self.calls, 3)  # one retry for the silent match

    async def test_background_leaves_room_for_coupons(self):
        feed = sport.Feed() if hasattr(sport, 'Feed') else sport.feed
        feed.calls.clear(); feed.calls.extend([time.time()] * 70)
        with mock.patch.object(sport, 'KEY', 'x'):
            self.assertIsNone(await feed.get('pari/matches'))
        feed.calls.clear()
