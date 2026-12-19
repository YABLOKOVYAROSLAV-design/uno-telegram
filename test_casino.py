"""Casino rules. Run with python -m unittest test_casino."""
from math import comb
from unittest import TestCase
from unittest.mock import patch

import casino


class Plinko(TestCase):
    def state(self):
        return dict(balance=1000, round=None, history=[])

    def test_return_to_player(self):
        for risk, table in casino.PLINKO.items():
            self.assertEqual(len(table), casino.PLINKO_ROWS + 1)
            self.assertEqual(table, table[::-1])
            rtp = sum(comb(12, k) * m for k, m in enumerate(table)) / 4096 / 10
            self.assertTrue(0.89 <= rtp <= 0.91, (risk, rtp))

    def test_drop(self):
        s = self.state()
        with patch('casino.randbelow', side_effect=[0] * 12):
            casino.step(s, 'plinko', 100, 'high')
        g = s['history'][0]
        self.assertEqual((g['mode'], g['risk'], g['path'], g['pay']), ('plinko', 'high', [0] * 12, 16000))
        self.assertEqual(s['balance'], 1000 - 100 + 16000)
        self.assertIsNone(s['round'])

    def test_centre_and_payout_is_whole(self):
        s = self.state()
        with patch('casino.randbelow', side_effect=[0, 1] * 6):
            casino.step(s, 'plinko', 100, 'low')
        self.assertEqual(s['history'][0]['pay'], 50)
        self.assertEqual(s['balance'], 950)

    def test_checks(self):
        self.assertRaises(ValueError, casino.step, self.state(), 'plinko', 100, 'mega')
        self.assertRaises(ValueError, casino.step, self.state(), 'plinko', 75, 'low')
        self.assertRaises(ValueError, casino.step, dict(self.state(), balance=40), 'plinko', 50, 'low')

class Arcade18(TestCase):
    def test_dice(self):
        for risk,total in [('eight',3240),('pair',3240),('high',3240)]:
            payouts=[]
            for x in range(6):
                for y in range(6):
                    state=dict(balance=100,round=None,history=[])
                    with patch('casino.randbelow',side_effect=[x,y]):
                        casino.step(state,'dice',100,risk)
                    payouts.append(state['balance'])
            self.assertEqual(sum(payouts),total)

    def test_virtual_limits(self):
        import club
        for key,cap in [('21',50000),('durak',50000),('poker',100000)]:
            self.assertEqual(max(club.stakes(key)),cap)
        self.assertEqual(max(casino.STAKES),15000)
        s=dict(balance=25000,round=None,history=[])
        for bad in (50000,25000,15001,True):
            with self.assertRaises(ValueError):
                casino.step(s,'mine',bad,None)
        casino.step(s,'mine',15000,None)
        self.assertEqual(s['balance'],10000)

class Odds21(TestCase):
    def test_slots(self):
        from itertools import product
        payouts = []
        for reels in product(range(6), repeat=3):
            s = dict(balance=100, history=[])
            with patch('casino.randbelow', side_effect=reels):
                casino.step(s, 'slots', 100)
            payouts.append(s['balance'])
        self.assertEqual((payouts.count(1740), payouts.count(100), sum(payouts)), (6, 90, 19440))

    def test_pockets(self):
        for risk, table in casino.PLINKO.items():
            n = sum(comb(12,k) for k,v in enumerate(table) if v>10)
            self.assertEqual(n, 598 if risk=='low' else 158)

    def test_mine(self):
        for old in [False, True]:
            s = dict(balance=100, history=[])
            casino.step(s, 'mine', 100)
            if old:
                del s['round']['rules']
            with patch('casino.randbelow',return_value=3):
                casino.step(s, 'dig', 0)
            self.assertEqual(bool(s['round']), old)
        s = dict(balance=100, history=[])
        casino.step(s, 'mine', 100)
        with patch('casino.randbelow',return_value=4):
            for i in range(12):
                casino.step(s, 'dig', i)
        self.assertEqual(s['balance'], 163800)

    def test_routes(self):
        for i,(chance,factor) in enumerate(casino.ROUTES):
            self.assertEqual(chance*factor,9000)
            for roll in [chance-1,chance]:
                s = dict(balance=100, history=[])
                casino.step(s, 'flight', 100)
                with patch('casino.randbelow',return_value=roll):
                    casino.step(s, 'route', i)
                if roll<chance:
                    casino.step(s, 'take', None)
                self.assertEqual(s['balance'],factor if roll<chance else 0)
