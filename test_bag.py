"""Мешок Деда Мороза (Новогодний сезон, волна 2). Run with python -m unittest test_bag."""
from collections import Counter
from contextlib import closing
from unittest.mock import patch
import json
import unittest

import bag
import bank
import club
import season
import server
import tourney
from test_season import Base, C, at


def table(ps, bagged=None, stake=1000):
    """A started bag match with the given players; bagged is the bag with the NEXT token LAST (it pops)."""
    s = club.table('bag')
    s.update(ps=list(ps), names={q: 'User ' + q for q in ps}, stake=stake, phase='game')
    bag.start(s)
    if bagged is not None:
        s['_bag'] = list(reversed(bagged))
    return s


def draws(s, *ops):
    for op in ops:
        bag.go(s, s['turn'], op, {})
    return s


class Rules(unittest.TestCase):
    def test_composition(self):
        t = bag.tokens()
        self.assertEqual(len(t), 34)
        self.assertEqual(bag.SIZE, 34)
        c = Counter(t)
        self.assertEqual({k: c['g%d' % k] for k in (1, 2, 3, 4, 5, 8)}, {1: 4, 2: 5, 3: 4, 4: 3, 5: 2, 8: 2})
        self.assertEqual(sum(v for k, v in c.items() if k[0] == 'g'), 20)
        self.assertEqual((c['star'], c['mitt'], c['coal']), (4, 2, 8))
        self.assertEqual(sum(int(k[1:]) * v for k, v in c.items() if k[0] == 'g'), 1 * 4 + 2 * 5 + 3 * 4 + 4 * 3 + 5 * 2 + 8 * 2)

    def test_odds(self):
        self.assertEqual(bag.chance(bag.tokens()), 23.5)       # «первый жетон сгорает с шансом около 24%»
        self.assertEqual(bag.chance(['coal'] * 6 + ['g1'] * 16), 27.3)     # the mockup: 6 coal of 22 left
        self.assertEqual(bag.chance([]), 0.0)
        info = bag.counts(['coal', 'g8', 'g8', 'star', 'mitt'])
        self.assertEqual((info['gifts'], info['stars'], info['mittens'], info['coal'], info['left'], info['size']), (2, 1, 1, 1, 5, 34))
        self.assertEqual(info['values']['8'], 2)

    def test_start_shuffles_a_full_bag_and_rotates_the_first_player(self):
        s = table('abc')
        self.assertEqual(sorted(s['_bag']), sorted(bag.tokens()))
        self.assertEqual(s['turn'], 'a')
        s2 = club.table('bag')
        s2.update(ps=list('abc'), names={}, stake=500, phase='game', button=4)
        bag.start(s2)
        self.assertEqual(s2['turn'], 'b')
        orders = {tuple(table('abc')['_bag']) for _ in range(5)}
        self.assertGreater(len(orders), 1)                     # server randomness, not a fixed order

    def test_gifts_stars_and_turn_order(self):
        s = table('abc', ['g3', 'g5', 'g2', 'star', 'g8', 'g1', 'g1'])
        draws(s, 'draw')
        self.assertEqual((s['scores']['a'], s['turn']), (3, 'b'))
        draws(s, 'draw', 'draw')                               # b +5, c +2
        self.assertEqual(s['turn'], 'a')
        draws(s, 'draw')                                       # a: star doubles 3 -> 6
        self.assertEqual(s['scores']['a'], 6)
        self.assertEqual(s['last']['token'], 'star')
        draws(s, 'stand')                                      # b stops on 5
        self.assertEqual((s['state']['b'], s['turn']), ('stop', 'c'))
        draws(s, 'draw')                                       # c +8
        self.assertEqual((s['scores']['c'], s['turn']), (10, 'a'))   # b is skipped from now on
        self.assertEqual(bag.ops(s, 'b'), {})
        self.assertEqual(bag.ops(s, 'a'), {'draw': 'Тянуть', 'stand': 'Хватит'})

    def test_star_on_zero_keeps_zero(self):
        s = draws(table('abc', ['star']), 'draw')
        self.assertEqual(s['scores']['a'], 0)

    def test_mitten_saves_once_and_only_one_is_held(self):
        s = table('abc', ['mitt', 'g1', 'g1', 'mitt', 'g1', 'g1', 'coal', 'g1', 'g1', 'coal'])
        draws(s, 'draw', 'draw', 'draw')
        self.assertTrue(s['mitten']['a'])
        draws(s, 'draw')                                       # a: second mitten is lost, still one
        self.assertTrue(s['mitten']['a'] and s['last']['lost'])
        draws(s, 'draw', 'draw', 'draw')                       # b, c, then a draws coal: the mitten saves
        self.assertEqual(s['state']['a'], 'play')
        self.assertFalse(s['mitten']['a'])
        self.assertTrue(s['last']['saved'])
        draws(s, 'draw', 'draw', 'draw')                       # b, c, a: coal without a mitten burns
        self.assertEqual(s['state']['a'], 'burn')
        self.assertEqual(s['before']['a'], 0)
        self.assertTrue(s['last']['burned'])

    def test_burn_keeps_the_score_before(self):
        s = table('abc', ['g5', 'g1', 'g1', 'g8', 'g1', 'g1', 'coal'])
        draws(s, 'draw', 'draw', 'draw', 'draw', 'draw', 'draw', 'draw')
        self.assertEqual((s['state']['a'], s['before']['a'], s['scores']['a']), ('burn', 13, 13))

    def test_winner_is_best_unburned_even_with_fewer_points(self):
        s = table('abc', ['g8', 'g1', 'g2', 'g8', 'coal', 'coal', 'coal'], stake=2500)
        draws(s, 'draw', 'draw', 'draw')                       # a 8, b 1, c 2
        draws(s, 'draw', 'stand', 'draw')                      # a 16, b stops on 1, c burns
        draws(s, 'draw')                                       # a burns on 16
        self.assertEqual(s['phase'], 'done')
        self.assertEqual(s['winners'], ['b'])
        self.assertEqual(s['paid'], dict(a=0, b=7500, c=0))
        self.assertEqual(bag.groups(s), [['b'], ['a'], ['c']])

    def test_all_burned_the_longest_risk_wins(self):
        s = table('abc', ['g3', 'g8', 'g1', 'coal', 'coal', 'g4', 'coal'])
        draws(s, 'draw', 'draw', 'draw', 'draw', 'draw', 'draw', 'draw')   # a 3 burns at 3, b 8 burns at 8, c 1+4 burns at 5
        self.assertEqual(s['phase'], 'done')
        self.assertEqual({q: s['state'][q] for q in 'abc'}, dict(a='burn', b='burn', c='burn'))
        self.assertEqual(s['winners'], ['b'])
        self.assertEqual(bag.groups(s), [['b'], ['c'], ['a']])

    def test_tie_splits_the_pot(self):
        s = table('abc', ['g4', 'g4', 'g1', 'g1'], stake=1000)
        draws(s, 'draw', 'draw', 'draw', 'stand', 'stand', 'stand')
        self.assertEqual(s['winners'], ['a', 'b'])
        self.assertEqual(s['paid'], dict(a=1500, b=1500, c=0))
        s = table('abc', [], stake=1000)
        s['_bag'] = ['g1']
        draws(s, 'stand', 'stand', 'stand')
        self.assertEqual(s['winners'], ['a', 'b', 'c'])          # nobody drew: everyone gets the stake back
        self.assertEqual(sum(s['paid'].values()), 3000)

    def test_empty_bag_stops_everyone(self):
        s = table('abc', ['g2', 'g3'])
        s['_bag'] = s['_bag'][-2:]
        draws(s, 'draw', 'draw')
        self.assertEqual(s['phase'], 'done')
        self.assertEqual(s['winners'], ['b'])
        self.assertIn('Мешок опустел', s['log'])

    def test_line(self):
        s = table('abc', ['g8', 'coal', 'coal', 'g8', 'g1'], stake=2500)
        draws(s, 'draw', 'draw', 'draw', 'draw', 'stand')       # a 8, b burns, c burns, a 16 alone and stops
        self.assertEqual(s['phase'], 'done')
        text = bag.line(s, {'a': 7350, 'b': -2500, 'c': -2500}, s['names'])
        self.assertEqual(text, '🎅 Мешок: User a вытянул(а) 16 очков и забрал(а) 9 850 ₽, двое сгорели на угле')
        self.assertEqual([bag.plural(n) for n in (1, 2, 5, 11, 21, 31, 14)], ['очко', 'очка', 'очков', 'очков', 'очко', 'очко', 'очков'])


class Seats(Base):
    """Helpers for Мешок through the club API."""

    def auth(self, raw):
        return ('room', raw, 'User ' + raw, '')

    def club(self, uid, op='view', t=None, **extra):
        self.db.commit()
        with patch('time.time', return_value=t or self.now):
            view = club.transact(server.connect, self.auth, dict(auth=uid, k='bag', op='view'))
            if op == 'view':
                return view
            return club.transact(server.connect, self.auth, dict(auth=uid, k='bag', op=op, rev=view['rev'], **extra))

    def setUp(self):
        super().setUp()
        self.now = at(0, 15)

    def body(self):
        return json.loads(bank.first(self.db, "SELECT body FROM club_tables WHERE chat=? AND game='bag'", C))

    def rig(self, tokens):
        s = self.body()
        s['_bag'] = list(reversed(tokens))
        self.db.execute("UPDATE club_tables SET body=? WHERE chat=? AND game='bag'", (json.dumps(s), C))
        self.db.commit()

    def sit(self, players='123', stake=2500):
        for u in players:
            self.club(u, 'join')
        self.club(players[0], 'stake', n=stake)
        for u in players:
            self.club(u, 'ready')
        return self.club(players[0], 'start')


class Table(Seats):
    """Мешок through the club API: buy-ins, the hidden bag, the 20 s clock, payouts, rake and the season."""

    def test_lobby_rules(self):
        self.club('1', 'join')
        v = self.club('1')
        self.assertEqual(v['stakes'], [500, 1000, 2500, 5000, 10000, 25000])
        self.assertEqual(v['timer10'], 20)
        self.assertEqual(v['bagSize'], 34)
        self.assertEqual(v['bagRules']['firstCoal'], 23.5)
        self.assertNotIn('tour', v['ops'])                    # 15:00: no tournament
        with self.assertRaisesRegex(ValueError, 'взнос'):
            self.club('1', 'stake', n=2000)
        with self.assertRaisesRegex(ValueError, 'формат'):
            self.club('1', 'config10', field='timer10', n=60)
        self.club('2', 'join')
        for u in '12':
            self.club(u, 'ready')
        self.assertNotIn('start', self.club('1')['ops'])       # three players at least
        self.club('3', 'join')
        self.club('3', 'ready')
        self.assertIn('start', self.club('1')['ops'])

    def test_match_pays_the_pot_minus_rake_and_mints_nothing(self):
        for u in '1234':
            self.club(u)                                       # the first visit of the day pays its own bonus
        total, fund = self.money(), self.fund()
        w = {u: self.wallet(u) for u in '1234'}
        v = self.sit('1234', 2500)
        self.assertEqual(v['phase'], 'game')
        self.assertEqual([self.wallet(u) for u in '1234'], [w[u] - 2500 for u in '1234'])
        self.assertNotIn('_bag', v)
        self.assertEqual(v['bag']['left'], 34)
        self.assertEqual((v['pot'], v['prize']), (10000, 9800))          # «Банк 9 800 ₽» on the mockup
        self.assertEqual(bank.ingame(self.db, C, '1')['tables'], 2500)
        self.rig(['g8', 'coal', 'g2', 'g1', 'star', 'g3', 'g5', 'g4'])
        v = self.club('1', 'draw')                             # 1: 8
        self.assertEqual((v['scores']['1'], v['actor'], v['bag']['left']), (8, '2', 7))
        self.assertEqual(v['last']['token'], 'g8')
        v = self.club('2', 'draw')                             # 2 burns
        self.assertEqual(v['state']['2'], 'burn')
        self.assertEqual(v['coalChance'], 0.0)
        self.club('3', 'draw')                                 # 3: 2
        self.club('4', 'draw')                                 # 4: 1
        v = self.club('1', 'draw')                             # 1: star -> 16
        self.assertEqual((v['scores']['1'], v['leader']), (16, 16))
        self.club('3', 'stand')
        self.club('4', 'stand')
        v = self.club('1', 'stand')
        self.assertEqual(v['phase'], 'done')
        self.assertEqual(v['winners'], ['1'])
        self.assertEqual(v['bagLeft'], ['g4', 'g5', 'g3'])      # shown after the match
        self.assertEqual(self.wallet('1'), w['1'] - 2500 + 9800)
        self.assertEqual([self.wallet(u) for u in '234'], [w[u] - 2500 for u in '234'])
        self.assertEqual(self.fund(), fund + 200)              # 2% of the 10 000 pot
        self.assertEqual(self.money(), total)
        post = [p for p in self.posts() if 'Мешок' in p][-1]
        self.assertEqual(post, '🎅 Мешок: User 1 вытянул(а) 16 очков и забрал(а) 9 800 ₽, один сгорел на угле')
        self.assertEqual(bank.ingame(self.db, C, '1')['tables'], 0)
        # Season: every player counted a match, the winner also a win; the task for a big Мешок win counts.
        self.assertEqual(self.snow('1', 'game'), season.MATCH_SNOW + season.WIN_SNOW)
        self.assertEqual(self.snow('2', 'game'), season.MATCH_SNOW)
        self.assertEqual(bank.first(self.db, "SELECT count(*) FROM season_ev WHERE c=? AND u='1' AND metric='bagwin'", C), 1)
        self.assertEqual(bank.first(self.db, "SELECT count(*) FROM season_ev WHERE c=? AND metric='play' AND g='bag'", C), 4)

    def test_turn_clock_says_stop(self):
        self.sit('123', 500)
        self.rig(['g5', 'g1', 'g1', 'g2'])
        self.club('1', 'draw')
        v = self.club('2', t=self.now + 19)
        self.assertEqual(v['actor'], '2')
        self.assertGreater(v['left10'], 0)
        v = self.club('3', t=self.now + 21)                   # anyone's view moves the clock
        self.assertEqual(v['state']['2'], 'stop')
        self.assertEqual(v['actor'], '3')
        self.assertTrue(v['moved10'])
        self.assertIn('User 2 · время хода вышло', v['log'])

    def test_view_is_reconnect_safe_and_hides_the_bag(self):
        self.sit('123', 500)
        before = self.body()
        v = self.club('2')
        self.assertNotIn('_bag', v)
        self.assertEqual(v['bag']['left'], len(before['_bag']))
        self.assertEqual(self.body()['_bag'], before['_bag'])  # reading never reshuffles
        with self.assertRaisesRegex(ValueError, 'недоступно'):
            self.club('2', 'draw')                             # not your turn

    def test_season_toy_for_the_winner(self):
        self.sit('123', 1000)
        self.rig(['g8', 'g1', 'g1'])
        self.club('1', 'draw')
        with patch.object(season.secrets, 'randbelow', return_value=0):
            for u in '23':
                self.club(u, 'stand')
            self.club('1', 'stand')
        self.assertEqual(len(self.toys('1', 'bag')), 1)
        self.assertEqual(self.toys('2', 'bag'), [])
        # 1 000 ₽ is below the 2 500 ₽ task stake
        self.assertEqual(bank.first(self.db, "SELECT count(*) FROM season_ev WHERE metric='bagwin'"), 0)

    def test_no_toy_at_85_percent(self):
        self.sit('123', 1000)
        self.rig(['g8', 'g1', 'g1'])
        self.club('1', 'draw')
        with patch.object(season.secrets, 'randbelow', return_value=season.WIN_TOY):
            for u in '23':
                self.club(u, 'stand')
            self.club('1', 'stand')
        self.assertEqual(self.toys('1', 'bag'), [])


class Tournament(Seats):
    def setUp(self):
        super().setUp()
        self.now = at(1, 20, 30)

    def test_free_bag_table_scores_by_unburned_then_burned(self):
        for u in '1234':
            self.club(u)
        total = self.money()
        for u in '1234':
            self.club(u, 'join')
        v = self.club('1')
        self.assertTrue(v['tour'])
        self.assertEqual(v['stake'], tourney.CHIPS['bag'])
        for u in '1234':
            self.club(u, 'ready')
        self.club('1', 'start')
        self.rig(['g5', 'coal', 'g2', 'g8', 'g1', 'coal', 'g4'])
        self.club('1', 'draw')     # 1: 5
        self.club('2', 'draw')     # 2 burns at 0
        self.club('3', 'draw')     # 3: 2
        self.club('4', 'draw')     # 4: 8
        self.club('1', 'stand')    # 1 stops on 5
        self.club('3', 'draw')     # 3: 3
        v = self.club('4', 'draw')     # 4 burns at 8
        self.assertEqual(v['state']['4'], 'burn')
        v = self.club('3', 'stand')
        self.assertEqual(v['phase'], 'done')
        self.assertEqual(v['tourPts'], {'1': 5, '3': 3, '4': 1, '2': 0})
        self.assertEqual(self.money(), total)               # free: no wallet, no rake
        with closing(server.connect()) as db:
            rows = {r['u']: r for r in tourney.standings(db, C, bank.day(self.now))}
        self.assertEqual(rows['1']['best'], {'bag': 5})
        self.assertIn('Мешок', [p for p in self.posts() if 'Турнир дня' in p][-1])


if __name__ == '__main__':
    unittest.main()
