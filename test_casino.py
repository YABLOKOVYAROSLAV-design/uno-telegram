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


class Jackpot(TestCase):
    """Progressive jackpot: 2% of each stake, chance by stake size and pot, pot to the wallet, no money from the fund."""
    C = -1001

    def setUp(self):
        import sqlite3, tempfile
        from contextlib import closing
        from pathlib import Path
        import bank, club, sport
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'x.sqlite'
        self.connect = lambda: sqlite3.connect(path)
        self.closing = closing
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE rooms(key TEXT PRIMARY KEY, chat INTEGER UNIQUE, state TEXT NOT NULL)')
            db.execute("INSERT INTO rooms VALUES('k',?,'{}')", (self.C,))
            club.schema(db); sport.schema(db); bank.schema(db); casino.schema(db)
            for u, n in (('1', 'Аня'), ('2', 'Боря')):
                bank.ensure(db, self.C, u, n)
                bank.log(db, self.C, u, 0, 'award', 100_000, 100_000, 'test')

    def fund_in(self, n):
        import bank
        with self.closing(self.connect()) as db, db:
            bank.to_fund(db, self.C, '', 0, 'tax', n, 'test')

    def q(self, sql, *a):
        import bank
        with self.closing(self.connect()) as db:
            return bank.first(db, sql, *a)

    def fund(self):
        return self.q('SELECT coalesce(sum(n),0) FROM b11_fund WHERE c=?', self.C)

    def safe(self, u):
        return self.q('SELECT safe FROM b11_user WHERE c=? AND u=?', self.C, u)

    def play(self, u='1', action='view', arg=None, rev=None, risk=None):
        names = {'1': 'Аня', '2': 'Боря'}
        auth = lambda raw: ('k', u, names[u], None)
        if action != 'view' and rev is None:
            rev = casino.transact(self.connect, auth, dict(auth='x'))['rev']
        return casino.transact(self.connect, auth, dict(auth='x', action=action, arg=arg, rev=rev, risk=risk, rules=21))

    def set_pot(self, n):
        self.play()
        with self.closing(self.connect()) as db, db:
            db.execute('UPDATE jackpot SET pot=? WHERE c=?', (n, self.C))

    def test_starts_empty_and_fund_pays_nothing(self):
        self.fund_in(200_000)
        self.assertEqual(self.play()['jackpot']['pot'], 0)
        self.assertEqual(self.play('2')['jackpot']['pot'], 0)
        self.assertEqual(self.fund(), 200_000)

    def test_two_percent_costs_player_nothing(self):
        self.fund_in(100_000)
        self.play()                          # the first visit of the day adds the daily bonus
        before = self.safe('1')
        with patch('casino.lucky', return_value=False), patch('casino.randbelow', side_effect=[0, 1, 2]):
            b = self.play('1', 'slots', 5000)
        self.assertEqual(b['balance'], before - 5000)          # three different symbols pay zero, nothing else taken
        self.assertEqual(b['jackpot']['pot'], 100)             # 2% of 5 000
        self.assertEqual(b['jackpot']['won'], 0)
        self.assertEqual(self.fund(), 100_000)                 # the fund pays nothing into the pot

    def test_hit_pays_pot_posts_and_restarts_from_zero(self):
        self.fund_in(200_000)
        self.set_pot(50_000)
        self.play('2')
        with patch('casino.lucky', return_value=False), patch('casino.randbelow', side_effect=[0, 1, 2]):
            self.play('2', 'slots', 10_000)                     # pot 50 200
        before = self.safe('1')
        with patch('casino.lucky', return_value=True), patch('casino.randbelow', side_effect=[0, 1, 2]):
            b = self.play('1', 'slots', 1000)                   # pot 50 220 falls to Аня
        self.assertEqual(b['jackpot']['won'], 50_220)
        self.assertEqual(b['balance'], before - 1000 + 50_220)
        self.assertEqual(b['jackpot']['pot'], 0)               # grows again from stakes only
        self.assertEqual(b['jackpot']['last']['name'], 'Аня')
        self.assertEqual(self.fund(), 200_000)
        text = self.q("SELECT text FROM club_messages WHERE chat=? AND game='casino'", self.C)
        self.assertIn('Аня забирает 50 220 ₽', text)
        self.assertIn('Новый джекпот копится со ставок', text)
        self.assertIn('джекпот 50 220 ₽', self.q("SELECT label FROM b11_tx WHERE u='1' AND kind='casino' ORDER BY id DESC LIMIT 1"))

    def test_hit_in_quiet_group(self):
        self.set_pot(50_000)
        with self.closing(self.connect()) as db, db:
            db.execute("INSERT INTO club_quiet VALUES(?,'casino')", (self.C,))
        with patch('casino.lucky', return_value=True), patch('casino.randbelow', side_effect=[0, 1, 2]):
            b = self.play('1', 'slots', 100)
        self.assertEqual((b['jackpot']['won'], b['jackpot']['pot']), (50_002, 0))
        self.assertEqual(self.q("SELECT count(*) FROM club_messages WHERE game='casino'"), 0)

    def test_only_new_stakes_are_tickets(self):
        calls = []
        lucky = lambda stake, vol: calls.append(stake) or False
        with patch('casino.lucky', side_effect=lucky):
            b = self.play('1', 'flight', 2500)
            with patch('casino.randbelow', return_value=0):
                b = self.play('1', 'route', 0, rev=b['rev'])
                b = self.play('1', 'take', None, rev=b['rev'])
        self.assertEqual(calls, [2500])
        self.assertEqual(b['jackpot']['pot'], 50)

    def test_big_pot_is_not_a_positive_bet(self):
        # The audit case: a whale waits for a big pot and bets the top stake. The pot's expected value for a
        # stake must stay at or below the 2% that the stake puts in, at any pot and any stake.
        import bank
        t = 1_800_000_000
        with self.closing(self.connect()) as db, db:
            for started in (t, t - 30 * bank.DAY):
                for pot in (0, 10_000, 200_000, 820_000, 5_000_000):
                    vol = casino.volume(db, self.C, t, started, pot)
                    for stake in casino.STAKES:
                        expected = casino.chance(stake, vol) * pot / casino.MILLION
                        self.assertLessEqual(expected, stake * casino.JACKPOT_CUT / 100, (pot, stake))
        # With a pot of 820 000 the top stake now expects at most 300 ₽ from the pot, not tens of thousands.
        self.assertLessEqual(casino.chance(15_000, 820_000 * casino.FAIR) * 820_000 / casino.MILLION, 300)

    def test_view_shows_the_fair_volume(self):
        self.set_pot(100_000)
        self.assertEqual(self.play()['jackpot']['per1000'], 5000)   # 1 in 5 000 per 1 000 ₽ at a pot of 100 000

    def test_chance_and_adaptive_volume(self):
        import bank
        self.assertEqual(casino.chance(1000, casino.JACKPOT_VOLUME), 2857)         # 1 in 350 per 1 000 ₽
        self.assertEqual(casino.chance(5000, casino.JACKPOT_VOLUME), 14_285)  # five times the chance
        self.assertEqual(casino.chance(15_000, 100_000), casino.JACKPOT_MAX)       # never above 5% for one stake
        t = 1_800_000_000
        with self.closing(self.connect()) as db, db:
            self.assertEqual(casino.volume(db, self.C, t, t - 3 * bank.DAY), 350_000)   # first week: the default
            for k in range(1, 9):
                db.execute('INSERT INTO jackpot_day VALUES(?,?,?)', (self.C, casino.day(t - k * bank.DAY), 100_000))
            db.execute('INSERT INTO jackpot_day VALUES(?,?,?)', (self.C, casino.day(t), 999_999))   # today does not count yet
            self.assertEqual(casino.volume(db, self.C, t, t - 30 * bank.DAY), 700_000)
            db.execute('DELETE FROM jackpot_day')
            self.assertEqual(casino.volume(db, self.C, t, t - 30 * bank.DAY), casino.JACKPOT_FLOOR)

    def test_about_once_a_week(self):
        # A week of stakes equal to the volume hits about once on average: the sum of chances is ~1.
        week = [1000] * 350
        self.assertAlmostEqual(sum(casino.chance(s, 350_000) for s in week) / casino.MILLION, 1, places=2)
