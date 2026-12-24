"""Турнир дня: free evening tournament across 21, Poker, Durak and Uno. Run with python -m unittest test_tourney."""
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
import tourney

C = -301
EVENING = bank.midnight('2026-12-21') + 20 * 3600 + 1800     # 20:30 Moscow
AFTERNOON = bank.midnight('2026-12-21') + 15 * 3600
CLOSE = bank.midnight('2026-12-21') + 23 * 3600


def rows(**games):
    """Build a standings row from {game: [points per match]}."""
    best = {g: sum(sorted(v, reverse=True)[:tourney.BEST]) for g, v in games.items()}
    bonus = tourney.VARIETY * len(games)
    return dict(best=best, bonus=bonus, total=sum(best.values()) + bonus, eligible=len(games) >= tourney.MIN_GAMES)


class Rules(unittest.TestCase):
    def test_window(self):
        self.assertFalse(tourney.open_now(bank.midnight('2026-12-21') + 19 * 3600 + 3599))
        self.assertTrue(tourney.open_now(bank.midnight('2026-12-21') + 20 * 3600))
        self.assertTrue(tourney.open_now(CLOSE - 1))
        self.assertFalse(tourney.open_now(CLOSE))
        self.assertEqual(tourney.closes(EVENING), CLOSE)
        self.assertEqual(tourney.opens(CLOSE + 60), bank.midnight('2026-12-22') + 20 * 3600)

    def test_places_and_points(self):
        where = tourney.places([['a'], ['b', 'c'], ['d']])
        self.assertEqual(where, dict(a=1, b=2, c=2, d=4))
        self.assertEqual([tourney.score(where[q]) for q in 'abcd'], [5, 3, 3, 0])
        self.assertEqual(tourney.places([['a', 'b'], ['c', 'd']]), dict(a=1, b=1, c=3, d=3))

    def test_three_best_and_variety(self):
        r = rows(uno=[5, 5, 5, 5, 3], poker=[1])
        self.assertEqual((r['best'], r['bonus'], r['total']), ({'uno': 15, 'poker': 1}, 6, 22))
        self.assertTrue(r['eligible'])
        self.assertFalse(rows(uno=[5, 5, 5])['eligible'])
        self.assertEqual(rows(**{'uno': [1], 'poker': [1], 'durak': [1], '21': [1]})['bonus'], 12)

    def test_prizes_and_ties(self):
        def table(*totals, eligible=True):
            return [dict(u=str(i), total=t, eligible=eligible) for i, t in enumerate(totals)]
        self.assertEqual(tourney.prizes(table(30, 20, 10, 5)), {'0': 25000, '1': 12000, '2': 8000})
        # Two tied at the top share 1st and 2nd: (25 000 + 12 000) / 2.
        self.assertEqual(tourney.prizes(table(30, 30, 10)), {'0': 18500, '1': 18500, '2': 8000})
        # Three tied for 3rd split the 8 000.
        tied = tourney.prizes(table(30, 20, 10, 10, 10))
        self.assertEqual([tied[str(i)] for i in range(5)], [25000, 12000, 2667, 2667, 2666])
        self.assertEqual(sum(tied.values()), 45000)
        self.assertEqual(tourney.prizes(table(30, 20, eligible=False)), {})

    def test_club_groups(self):
        poker = dict(k='poker', ps=['a', 'b', 'c'], paid=dict(a=0, b=2500, c=500))
        self.assertEqual(tourney.club_groups(poker), [['b'], ['c'], ['a']])
        black = dict(k='21', ps=['a', 'b', 'c'], paid=dict(a=200, b=0, c=200))
        self.assertEqual(tourney.club_groups(black), [['a', 'c']])
        durak = dict(k='durak', ps=['a', 'b', 'c'], out=['c', 'a'], loser='b', winners=['c', 'a'])
        self.assertEqual(tourney.club_groups(durak), [['c'], ['a'], ['b']])
        draw = dict(k='durak', ps=['a', 'b'], out=['a', 'b'], loser=None, winners=[])
        self.assertEqual(tourney.club_groups(draw), [])
        duo = dict(mode='duo', players=['a', 'b', 'c', 'd'], winners=['a', 'c'])
        self.assertEqual(tourney.uno_groups(duo), [['a', 'c'], ['b', 'd']])


class Evening(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        override = patch.object(server, 'DB', str(Path(temp.name) / 'game.sqlite'))
        override.start()
        self.addCleanup(override.stop)
        server.setup()
        self.clock = patch('time.time', return_value=EVENING)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        with closing(server.connect()) as db, db:
            db.execute("INSERT INTO rooms VALUES('room',?,?)", (C, json.dumps(game.lobby())))
            for u in '1234':
                bank.ensure(db, C, u, 'User ' + u)
            bank.log(db, C, '1', EVENING, 'award', 7000, 7000, 'start')
            bank.to_fund(db, C, '', EVENING, 'rake', 100000, 'test fund')
            db.execute('DELETE FROM club_messages')

    def club(self, uid, k, op='view', **extra):
        view = club.transact(server.connect, lambda raw: ('room', raw, 'User ' + raw, ''), dict(auth=uid, k=k, op='view'))
        if op == 'view':
            return view
        return club.transact(server.connect, lambda raw: ('room', raw, 'User ' + raw, ''),
                             dict(auth=uid, k=k, op=op, rev=view['rev'], **extra))

    def wallets(self):
        with closing(server.connect()) as db:
            return dict(db.execute('SELECT u,safe FROM b11_user WHERE c=? ORDER BY u', (C,)))

    def test_free_blackjack_table_scores_points(self):
        before = self.wallets()
        self.club('2', '21', 'join')
        self.club('3', '21', 'join')
        self.club('4', '21', 'join')
        lobby = self.club('2', '21')
        self.assertTrue(lobby['tour'] and lobby['tourOpen'])
        self.assertEqual(lobby['stake'], tourney.CHIPS['21'])
        self.assertNotIn('stake', lobby['ops'])
        self.assertIn('tour', lobby['ops'])
        # Wallets of 2 and 3 are empty: the tournament still lets them play.
        self.club('2', '21', 'ready')
        self.club('3', '21', 'ready')
        self.club('4', '21', 'ready')
        v = self.club('2', '21', 'start')
        while v['phase'] == 'game':
            v = self.club(v['actor'], '21', 'stand')
        self.assertEqual(self.wallets(), before)
        with closing(server.connect()) as db:
            got = dict(db.execute('SELECT u,pts FROM tour_result WHERE c=? AND g=?', (C, '21')))
            fund = bank.fund_total(db, C)
            post = db.execute("SELECT text FROM club_messages WHERE game='21'").fetchone()[0]
        self.assertEqual(set(got), {'2', '3', '4'})
        self.assertEqual(v['tourPts'], got)
        self.assertEqual(fund, 100000)                 # no table commission from a free match
        self.assertIn('Турнир дня', post)
        self.assertIn('Очки турнира', post)

    def test_wallet_table_outside_the_evening(self):
        self.clock.stop()
        with patch('time.time', return_value=AFTERNOON):
            self.club('1', 'poker', 'join')
            v = self.club('1', 'poker')
            self.assertFalse(v['tour'])
            self.assertNotIn('tour', v['ops'])
            with self.assertRaises(ValueError):
                self.club('1', 'poker', 'tour')
        self.clock.start()
        # At 20:30 the host can switch the same lobby to the tournament and back.
        v = self.club('1', 'poker', 'tour')
        self.assertEqual((v['tour'], v['stake']), (True, tourney.CHIPS['poker']))
        v = self.club('1', 'poker', 'tour')
        self.assertEqual((v['tour'], v['stake']), (False, 1000))

    def test_tournament_needs_three_players(self):
        for u in '23':
            self.club(u, 'durak', 'join')
        for u in '23':
            self.club(u, 'durak', 'ready')
        v = self.club('2', 'durak')
        self.assertTrue(v['tour'])
        self.assertNotIn('start', v['ops'])
        with self.assertRaisesRegex(ValueError, 'недоступно'):
            self.club('2', 'durak', 'start')
        self.club('4', 'durak', 'join')
        self.club('4', 'durak', 'ready')
        self.assertIn('start', self.club('2', 'durak')['ops'])
        self.assertEqual(self.club('2', 'durak', 'start')['phase'], 'game')

    def test_tournament_lobby_cannot_start_after_23(self):
        for u in '234':
            self.club(u, 'durak', 'join')
        for u in '234':
            self.club(u, 'durak', 'ready')
        self.clock.stop()
        with patch('time.time', return_value=CLOSE + 60):
            with self.assertRaisesRegex(ValueError, 'закрыт'):
                self.club('2', 'durak', 'start')
            v = self.club('2', 'durak', 'tour')     # back to the wallet
            self.assertFalse(v['tour'])
        self.clock.start()

    def uno_finish(self):
        s = game.lobby()
        s.update(phase='game', players=['1', '2', '3'], names={q: 'User ' + q for q in '123'},
                 hands={'1': ['r5'], '2': ['b2', 'g3'], '3': ['y4', 'y7']}, pile=['r1'], color='r', turn='1',
                 deck=['g1', 'b1'], direction=1, penalty=0, forced=None, tour=True, rev=4, turnSince=EVENING)
        with closing(server.connect()) as db, db:
            db.execute('UPDATE rooms SET state=? WHERE chat=?', (json.dumps(s), C))
        with patch.object(server, 'auth', lambda raw: ('room', raw, 'User ' + raw, '')), \
             patch.object(server, 'wake_views', lambda key: None):
            return server.api(dict(auth='1', op='play', cards=['r5'], rev=4))

    def test_uno_counts_in_the_evening(self):
        before = self.wallets()
        v = self.uno_finish()
        self.assertEqual(v['phase'], 'game')          # two players still hold cards
        with closing(server.connect()) as db:
            self.assertFalse(db.execute('SELECT 1 FROM tour_result').fetchone())
        # A match of only two players never counts for the tournament.
        s = game.lobby()
        s.update(phase='game', players=['1', '2'], names={q: 'User ' + q for q in '12'},
                 hands={'1': ['r5'], '2': ['b2', 'g3']}, pile=['r1'], color='r', turn='1',
                 deck=['g1', 'b1'], direction=1, penalty=0, forced=None, tour=True, rev=9, turnSince=EVENING)
        with closing(server.connect()) as db, db:
            db.execute('UPDATE rooms SET state=? WHERE chat=?', (json.dumps(s), C))
        with patch.object(server, 'auth', lambda raw: ('room', raw, 'User ' + raw, '')), \
             patch.object(server, 'wake_views', lambda key: None):
            v = server.api(dict(auth='1', op='play', cards=['r5'], rev=9))
        self.assertEqual(v['phase'], 'done')
        self.assertIsNone(v['tourPts'])
        self.assertEqual(self.wallets(), before)
        # Three players: the last card leaves 1st place to the first out.
        s = game.lobby()
        s.update(phase='game', players=['1', '2', '3'], names={q: 'User ' + q for q in '123'},
                 hands={'1': ['r5'], '2': ['b2', 'g3'], '3': []}, places=['3'], pile=['r1'], color='r', turn='1',
                 deck=['g1', 'b1'], direction=1, penalty=0, forced=None, tour=True, rev=11, turnSince=EVENING)
        with closing(server.connect()) as db, db:
            db.execute('UPDATE rooms SET state=? WHERE chat=?', (json.dumps(s), C))
        with patch.object(server, 'auth', lambda raw: ('room', raw, 'User ' + raw, '')), \
             patch.object(server, 'wake_views', lambda key: None):
            v = server.api(dict(auth='1', op='play', cards=['r5'], rev=11))
        self.assertEqual(v['phase'], 'done')
        self.assertEqual(v['tourPts'], {'3': 5, '1': 3, '2': 1})
        self.assertEqual(self.wallets(), before)       # no regular win award in a tournament match
        with closing(server.connect()) as db:
            short, full = [r[0] for r in db.execute('SELECT body FROM results ORDER BY rev')]
        self.assertIn('Турнир дня · меньше 3 игроков', short)
        self.assertIn('Турнир дня · User 3 5, User 1 3, User 2 1', full)

    def test_evening_results_and_prizes(self):
        names = {q: 'User ' + q for q in '1234'}
        matches = [('uno', [['1'], ['2'], ['3']]), ('uno', [['1'], ['3'], ['2']]), ('uno', [['1'], ['2']]),
                   ('uno', [['1'], ['2']]), ('poker', [['2'], ['1'], ['4']]), ('durak', [['3'], ['2']]),
                   ('21', [['4']])]
        with closing(server.connect()) as db, db:
            # Two players alone never score: the match does not count.
            self.assertIsNone(tourney.record(db, C, 'uno', 50, ['1', '2'], [['1'], ['2']], names))
            for rev, (g, groups) in enumerate(matches):
                # A guest sits at every table and places nowhere, so each match has three players.
                players = sorted({q for grp in groups for q in grp} | ({'2'} if g == '21' else set()) | {'9'})
                tourney.record(db, C, g, rev, players, groups, names)
            table = {r['u']: r for r in tourney.standings(db, C, '2026-12-21')}
            self.assertEqual(tourney.tick(db, CLOSE - 1), 0)
            self.assertEqual(tourney.tick(db, CLOSE + 5), 1)
            self.assertEqual(tourney.tick(db, CLOSE + 60), 0)
            post = db.execute("SELECT text FROM club_messages WHERE game='home'").fetchone()[0]
            fund = bank.fund_total(db, C)
            late = tourney.record(db, C, 'uno', 99, ['1', '2'], [['2'], ['1']], names, t=CLOSE - 30)
        # User 1: Uno 5+5+5 (4th win ignored) + Poker 3 + bonus 6 = 24.
        self.assertEqual((table['1']['best'], table['1']['total']), ({'uno': 15, 'poker': 3}, 24))
        # User 2: Uno 3+3+3 (a 1 dropped) + Poker 5 + Durak 3 + 21 0 + bonus 12 = 29.
        self.assertEqual(table['2']['total'], 29)
        # User 3: Uno 1+3 + Durak 5 + bonus 6 = 15; user 4: Poker 1 + 21 5 + bonus 6 = 12.
        self.assertEqual((table['3']['total'], table['4']['total']), (15, 12))
        self.assertEqual(self.wallets(), {'1': 7000 + 12000, '2': 25000, '3': 8000, '4': 0})
        self.assertEqual(fund, 100000 - 45000)
        self.assertIn('Турнир дня', post)
        self.assertIn('1. User 2 · 29 очк.', post)
        self.assertIsNone(late)                       # the day is settled, later matches do not count

    def test_short_fund_pays_what_it_has(self):
        names = {q: 'User ' + q for q in '12'}
        with closing(server.connect()) as db, db:
            db.execute('DELETE FROM b11_fund')
            bank.to_fund(db, C, '', EVENING, 'rake', 30000, 'small fund')
            for rev, g in enumerate(['uno', 'poker']):
                tourney.record(db, C, g, rev, ['1', '2', '3'], [['1'], ['2']], names)
            tourney.tick(db, CLOSE + 5)
            post = db.execute("SELECT text FROM club_messages WHERE game='home'").fetchone()[0]
            self.assertEqual(bank.fund_total(db, C), 0)
        self.assertEqual(self.wallets()['1'], 7000 + 25000)
        self.assertEqual(self.wallets()['2'], 5000)
        self.assertIn('хватило на 30 000 ₽ из 45 000 ₽', post)

    def test_home_screen(self):
        v = club.transact(server.connect, lambda raw: ('room', raw, 'User ' + raw, ''), dict(auth='1', k='home', op='tour'))
        self.assertTrue(v['open'])
        self.assertEqual(v['prizes'], [25000, 12000, 8000])
        self.assertEqual(v['fund'], 100000)


if __name__ == '__main__':
    unittest.main()
