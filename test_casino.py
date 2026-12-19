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
            self.assertTrue(0.95 <= rtp <= 0.97, (risk, rtp))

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
        self.assertEqual(s['history'][0]['pay'], 40)
        self.assertEqual(s['balance'], 940)

    def test_checks(self):
        self.assertRaises(ValueError, casino.step, self.state(), 'plinko', 100, 'mega')
        self.assertRaises(ValueError, casino.step, self.state(), 'plinko', 75, 'low')
        self.assertRaises(ValueError, casino.step, dict(self.state(), balance=40), 'plinko', 50, 'low')

class Arcade18(TestCase):
    def test_dice(self):
        for risk,total in [('seven',3456),('pair',3456),('high',3450)]:
            payouts=[]
            for x in range(6):
                for y in range(6):
                    state=dict(balance=100,round=None,history=[])
                    with patch('casino.randbelow',side_effect=[x,y]):
                        casino.step(state,'dice',100,risk)
                    payouts.append(state['balance'])
            self.assertEqual(sum(payouts),total)

    def test_tower(self):
        for steps in range(1,7):
            state=dict(balance=100,round=None,history=[])
            casino.step(state,'tower',100)
            with patch('casino.randbelow',return_value=1):
                for _ in range(steps):
                    casino.step(state,'climb',0)
            if steps<6:
                casino.step(state,'take',None)
            self.assertEqual(state['balance'],96*3**steps//2**steps)

class StakeLimits(TestCase):
    def test_virtual_limits(self):
        import club
        for key,cap in [('21',50000),('durak',50000),('poker',100000)]:
            self.assertEqual(max(club.stakes(key)),cap)
        self.assertEqual(max(casino.STAKES),25000)
        s=dict(balance=25000,round=None,history=[])
        for bad in (50000,25001,True):
            with self.assertRaises(ValueError):
                casino.step(s,'mine',bad,None)
        casino.step(s,'mine',25000,None)
        self.assertEqual(s['balance'],0)
