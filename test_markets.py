"""Prediction markets. Run with python -m unittest test_markets."""
from contextlib import closing
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import json
import sqlite3
import tempfile
import time

import bank
import club
import markets
import sport


def gamma(i, yes=0.6, vol=1000, event=None, closed=False, uma=''):
    return dict(id=str(i), question=f'Question {i}?', slug=f'q-{i}', outcomes='["Yes", "No"]', outcomePrices=json.dumps([str(yes), str(round(1 - yes, 4))]),
                endDate='2027-01-01T00:00:00Z', volume24hr=vol, closed=closed, acceptingOrders=not closed, umaResolutionStatus=uma,
                events=[dict(id=event or f'e{i}')])


class Feed:
    def __init__(self, rows):
        self.rows = {r['id']: r for r in rows}

    def __call__(self, path, **params):
        if path == '/events':
            if 'tag_slug' in params:
                return []
            rows = sorted(self.rows.values(), key=lambda r: -r['volume24hr'])[params.get('offset', 0):][:params.get('limit', 100)]
            events = {}
            for r in rows:
                e = events.setdefault(r['events'][0]['id'], dict(id=r['events'][0]['id'], title=r.get('etitle', ''), tags=r.get('tags', []), markets=[]))
                e['markets'].append(r)
            return list(events.values())
        if path == '/markets' and 'slug' in params:
            return [r for r in self.rows.values() if r['slug'] == params['slug']]
        if path == '/markets':
            return sorted(self.rows.values(), key=lambda r: -r['volume24hr'])
        return self.rows[path.split('/')[-1]]


class Markets(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.connect = lambda: sqlite3.connect(Path(tmp.name) / 'm.sqlite')
        with closing(self.connect()) as db, db:
            club.schema(db); sport.schema(db); bank.schema(db); markets.schema(db)
            db.execute("CREATE TABLE rooms(key TEXT PRIMARY KEY,chat INTEGER UNIQUE,state TEXT NOT NULL)")
            db.execute("INSERT INTO rooms VALUES('room',-1,'{}')")
            for u in ('1', '2', '3'):
                bank.ensure(db, -1, u, 'P' + u)
                db.execute('UPDATE b11_user SET safe=100000 WHERE u=?', (u,))

    @staticmethod
    def tr(texts):
        return ['RU ' + x for x in texts]

    def safe(self, u):
        with closing(self.connect()) as db:
            return bank.first(db, 'SELECT safe FROM b11_user WHERE c=-1 AND u=?', u)

    def view(self, u='1'):
        with closing(self.connect()) as db:
            return markets.view(db, -1, u, 'P' + u)

    def messages(self):
        with closing(self.connect()) as db:
            return [t for t, in db.execute("SELECT text FROM club_messages WHERE game='markets'")]

    def test_top_two_per_event(self):
        rows = [gamma(i, vol=1000 - i, event='big' if i < 5 else None) for i in range(30)] + [gamma(99, yes=0.995, vol=5000)]
        markets.refresh(self.connect, tr=self.tr, get=Feed(rows))
        top = self.view()['top']
        self.assertEqual(len(top), 27)  # 30 markets, three extra from the big event dropped
        self.assertEqual([x['id'] for x in top[:3]], ['0', '1', '5'])  # two from the big event, the near-certain one skipped
        self.assertEqual(top[0]['outcomes'], ['Да', 'Нет'])
        self.assertEqual(top[0]['odds'][0], markets.odds(0.6))

    def bet(self, feed, mid='0', side=0, stake=1000, odds=0, nonce='aaaaaaaaaaaa', u='2'):
        return markets.bet_poly(self.connect, -1, u, 'P' + u, dict(m=mid, side=side, stake=stake, odds=odds, nonce=nonce), markets.one(mid, feed))

    def test_poly_bet_and_settle(self):
        feed = Feed([gamma(0, yes=0.5)])
        markets.refresh(self.connect, feed, tr=self.tr)
        k = self.bet(feed, odds=markets.odds(0.5))
        self.assertEqual(k, 1.9)
        self.assertEqual(self.safe('2'), 99000)
        self.assertEqual(self.bet(feed, odds=1.9), 'same')  # repeated nonce
        # Price drops before the next bet: rejected with the new odds.
        feed.rows['0'] = gamma(0, yes=0.6)
        with self.assertRaises(markets.Reject) as e:
            self.bet(feed, odds=1.9, nonce='bbbbbbbbbbbb')
        self.assertEqual(e.exception.extra['odds'], markets.odds(0.6))
        feed.rows['0'] = gamma(0, yes=1, closed=True, uma='resolved')
        markets.refresh(self.connect, feed, tr=self.tr)
        self.assertEqual(self.safe('2'), 99000 + 1900)
        self.assertEqual(self.view('2')['mine'][0]['pay'], 1900)
        self.assertIn('+900 ₽', self.messages()[0])

    def test_poly_void_refunds(self):
        feed = Feed([gamma(0, yes=0.5)])
        markets.refresh(self.connect, feed, tr=self.tr)
        self.bet(feed, side=1, odds=1.9)
        feed.rows['0'] = gamma(0, yes=0.5, closed=True, uma='resolved')
        markets.refresh(self.connect, feed, tr=self.tr)
        self.assertEqual(self.safe('2'), 100000)

    def test_unknown_market_rejected(self):
        feed = Feed([gamma(i, vol=1000 - i) for i in range(105)])
        markets.refresh(self.connect, feed, tr=self.tr)
        with self.assertRaises(markets.Reject):
            self.bet(feed, mid='104', odds=0)  # not in the top and not pinned
        self.assertIn('Добавлено', markets.pin(self.connect, -1, '9', 'https://polymarket.com/event/x/q-104', 'Свой заголовок', feed))
        self.assertEqual(self.view()['pinned'][0]['title'], 'Свой заголовок')
        self.assertTrue(self.bet(feed, mid='104', odds=0))

    def test_group_market(self):
        mid = markets.act(self.connect, -1, '1', 'P1', dict(op='create', q='Гоша опоздает?', options=['Да', 'Нет'], hours=1))['ok']
        own = lambda u, **b: markets.act(self.connect, -1, u, 'P' + u, dict(id=mid, **b))
        own(u='2', op='bet', side=0, stake=1000, nonce='b' * 12)
        own(u='3', op='bet', side=1, stake=3000, nonce='c' * 12)
        with self.assertRaises(markets.Reject):
            own(u='3', op='bet', side=0, stake=100, nonce='d' * 12)  # one side per player
        with self.assertRaises(markets.Reject):
            own(u='1', op='resolve', result=0)  # betting still open
        own(u='1', op='close')
        with self.assertRaises(markets.Reject):
            own(u='2', op='resolve', result=0)  # only the author
        own(u='1', op='resolve', result=0)
        self.assertEqual((self.safe('2'), self.safe('3')), (99000 + 4000, 97000))
        text = '\n'.join(self.messages())
        self.assertIn('Гоша опоздает?', text)
        self.assertIn('P2 · +3 000 ₽', text)

    def test_author_bets_group_votes(self):
        mid = markets.act(self.connect, -1, '1', 'P1', dict(op='create', q='Аня придёт?', options=['Да', 'Нет'], hours=1))['ok']
        own = lambda u, **b: markets.act(self.connect, -1, u, 'P' + u, dict(id=mid, **b))
        own('1', op='bet', side=0, stake=2000, nonce='a' * 12)   # the author bets: outcome goes to a vote
        own('2', op='bet', side=1, stake=2000, nonce='b' * 12)
        with self.assertRaises(markets.Reject):
            own('2', op='vote', result=1)                         # betting still open
        own('1', op='close')
        with self.assertRaises(markets.Reject):
            own('1', op='resolve', result=0)                      # the author no longer decides alone
        with self.assertRaises(markets.Reject):
            own('1', op='void')                                   # nor cancels during the vote
        own('1', op='vote', result=0); own('2', op='vote', result=1); own('3', op='vote', result=1)
        own('2', op='vote', result=0)                             # votes can change
        self.assertEqual(self.view()['own'][0]['votes'], [2, 1])
        own('4', op='vote', result=0)                             # third vote for one option settles it
        self.assertEqual((self.safe('1'), self.safe('2')), (102000, 98000))
        self.assertIn('голосование', '\n'.join(self.messages()))

    def test_vote_window_ends(self):
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO pm_own(c,author,aname,q,options,ends,t,vote) VALUES(-1,'1','P1','Q?','[\"Да\",\"Нет\"]',?,0,1)", (int(time.time()) - 3600,))
        markets.act(self.connect, -1, '2', 'P2', dict(op='vote', id=1, result=1))
        markets.act(self.connect, -1, '3', 'P3', dict(op='vote', id=1, result=1))
        with closing(self.connect()) as db, db:
            markets.settle(db, time.time() + markets.VOTE_HOURS * 3600)
        self.assertEqual(self.view()['own'][0]['status'], 'resolved')
        self.assertTrue(any('Приём ставок закрыт' in m for m in self.messages()))

    def test_group_market_void(self):
        mid = markets.act(self.connect, -1, '1', 'P1', dict(op='create', q='Будет снег?', options=['Да', 'Нет', 'Дождь'], hours=24))['ok']
        markets.act(self.connect, -1, '2', 'P2', dict(op='bet', id=mid, side=2, stake=700, nonce='e' * 12))
        markets.act(self.connect, -1, '1', 'P1', dict(op='void', id=mid))
        self.assertEqual(self.safe('2'), 100000)
        self.assertEqual(self.view()['own'][0]['status'], 'void')

    def test_topics_and_translation(self):
        rows = [gamma(i, vol=10000 - i) for i in range(160)]
        for r in rows[:120]:
            r['tags'] = [dict(slug=f'series-{r["id"]}'), dict(slug=('nba', 'economy', 'politics')[int(r['id']) // 40])]
        rows += [gamma(100, vol=1, event='kr'), gamma(101, vol=2, event='ec')]
        rows[-2]['question'] = 'Will Putin meet Zelensky in 2027?'
        rows[-1]['question'] = 'Will Bitcoin hit $200k?'
        rows[0]['oneDayPriceChange'] = 0.07
        markets.refresh(self.connect, tr=self.tr, get=Feed(rows))
        top = self.view()['top']
        cats = [x['cat'] for x in top]
        self.assertEqual(cats.count('sport'), markets.PER_CAT)   # 40 NBA markets lead by volume, capped at 30
        self.assertIn('ru', cats)
        self.assertIn('economy', cats)
        self.assertEqual(len(top), markets.TOP)
        x = next(x for x in top if x['id'] == '100')
        self.assertEqual(x['ru'], 'RU Will Putin meet Zelensky in 2027?')
        self.assertEqual(next(x for x in top if x['id'] == '0')['move'], 0.07)
        self.assertEqual(self.view()['cats']['ru'], 'Россия')

    def test_translate_backoff(self):
        markets.refresh(self.connect, tr=self.tr, get=Feed([gamma(i) for i in range(5)]))
        with closing(self.connect()) as db, db:
            db.execute('UPDATE pm_poly SET q_ru=NULL')
        calls = []
        def boom(texts):
            calls.append(len(texts)); raise OSError('429')
        try:
            markets.translate_new(self.connect, boom)
            markets.translate_new(self.connect, boom)
            self.assertEqual(len(calls), 1)  # paused after the first refusal
            with closing(self.connect()) as db:
                self.assertFalse(db.execute('SELECT count(*) FROM pm_poly WHERE q_ru IS NOT NULL').fetchone()[0])
        finally:
            markets._pause[0] = 0

    def test_top_skips_noise(self):
        rows = [gamma(i, vol=1000 - i) for i in range(12)]
        rows[0]['question'] = 'Spread: Bills (-2.5)'
        rows[1]['question'] = '49ers vs. Chargers: O/U 50.5'
        rows[2]['outcomePrices'] = '["0.02", "0.98"]'             # near-certain
        rows[3]['tags'] = [dict(slug='hide-from-new')]           # daily crypto ladder
        for r in rows[4:10]:
            r['tags'] = [dict(slug='sports'), dict(slug='esports')]  # only two tier-2 esports matches
        rows[10]['question'] = 'Will the match end in a draw?'
        rows[10]['etitle'] = 'Arsenal vs. Chelsea'
        markets.refresh(self.connect, tr=self.tr, get=Feed(rows))
        top = {x['id']: x for x in self.view()['top']}
        self.assertEqual(sorted(top, key=int), ['4', '5', '10', '11'])
        self.assertEqual(top['10']['q'], 'Arsenal vs. Chelsea — Will the match end in a draw?')

    def test_classify(self):
        self.assertEqual(markets.classify('Will Russia and Ukraine sign a ceasefire?', []), 'ru')
        self.assertEqual(markets.classify('Lakers vs. Celtics', []), 'sport')
        self.assertEqual(markets.classify('Fed decision in March?', ['economy']), 'economy')
        self.assertEqual(markets.classify('Who will win the 2028 presidential election?', []), 'politics')
        self.assertEqual(markets.classify('Will GTA VI release in 2026?', ['pop-culture']), 'fun')

    def test_slug(self):
        self.assertEqual(markets.slug_of('https://polymarket.com/event/fed-cut/fed-cut-march'), ('market', 'fed-cut-march'))
        self.assertEqual(markets.slug_of('polymarket.com/event/fed-cut'), ('event', 'fed-cut'))
        self.assertEqual(markets.slug_of('fed-cut-march'), ('market', 'fed-cut-march'))
