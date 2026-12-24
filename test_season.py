"""Новогодний сезон P28 Club, волна 1. Run with python -m unittest test_season."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
import json
import tempfile
import unittest

import bank
import business
import casino
import club
import economy
import game
import joint
import season
import server
import tourney

C = -4401
T0 = bank.midnight('2026-12-26') + 10 * 3600          # 26.12 10:00 МСК: the season starts here
FUND = 5_000_000
USERS = '1234'


def at(n, hour=12, minute=0):
    """Unix time of day n of the season (0 = 26 December) at hour:minute Moscow time."""
    return bank.midnight((date(2026, 12, 26) + timedelta(days=n)).isoformat()) + hour * 3600 + minute * 60


class Base(unittest.TestCase):
    launch = T0
    tasks = False         # daily tasks are random; most tests switch them off to count exact amounts

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        override = patch.object(server, 'DB', str(Path(temp.name) / 'season.sqlite'))
        override.start()
        self.addCleanup(override.stop)
        server.setup()
        self.db = server.connect()
        self.addCleanup(self.db.close)
        db = self.db
        db.execute("INSERT INTO rooms VALUES('room',?,?)", (C, json.dumps(game.lobby())))
        db.execute('INSERT INTO economy37(c,started,last_week) VALUES(?,?,?)', (C, T0 - 5 * bank.DAY, bank.week(T0)))
        db.execute('INSERT INTO b11_taxweek VALUES(?,?)', (C, bank.week(T0)))
        for u in USERS:
            bank.ensure(db, C, u, 'User ' + u)
            bank.log(db, C, u, T0 - 100, 'award', 1_000_000, 1_000_000, 'start')
        bank.to_fund(db, C, '', T0 - 100, 'rake', FUND, 'test fund')
        if not self.tasks:
            quiet = patch.object(season, 'make_tasks', lambda *a: None)
            quiet.start()
            self.addCleanup(quiet.stop)
        if self.launch:
            self.assertTrue(season.launch(db, self.launch))
        db.commit()

    # helpers
    def wallet(self, u):
        return bank.first(self.db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', C, u)

    def fund(self):
        return bank.fund_total(self.db, C)

    def money(self):
        """Every ruble of the club: wallets plus the fund. Season payouts never change it."""
        return bank.first(self.db, 'SELECT coalesce(sum(safe),0) FROM b11_user WHERE c=?', C) + self.fund()

    def snow(self, u, src=None):
        if src is None:
            return season.balance(self.db, C, u)
        return bank.first(self.db, 'SELECT coalesce(sum(n),0) FROM season_snow WHERE c=? AND u=? AND src=?', C, u, src)

    def posts(self):
        return [x for x, in self.db.execute('SELECT text FROM club_messages ORDER BY id')]

    def clear_posts(self):
        self.db.execute('DELETE FROM club_messages')

    def open_days(self, u, days):
        for n in days:
            season.open_gift(self.db, C, u, at(n))

    def toys(self, u, src=None):
        sql = 'SELECT toy FROM season_toy WHERE c=? AND u=?' + (' AND src=?' if src else '')
        return [x for x, in self.db.execute(sql, (C, u, src) if src else (C, u))]


class Frame(Base):
    def test_launch_once_and_start_post(self):
        self.assertEqual(season.started(self.db), T0)
        self.assertFalse(season.launch(self.db, T0 + 3600))
        self.assertEqual(season.started(self.db), T0)
        posts = self.posts()
        self.assertEqual(len(posts), 1)
        self.assertIn('Новый год в P28', posts[0])
        self.assertTrue(season.active(self.db, T0))
        self.assertTrue(season.active(self.db, season.END))
        self.assertFalse(season.active(self.db, season.END + 1))
        self.assertFalse(season.active(self.db, T0 - 1))
        self.assertEqual(bank.day(season.END), '2027-01-08')
        self.assertEqual(bank.day(season.END + 1), '2027-01-09')

    def test_no_launch_after_the_end(self):
        self.db.execute("DELETE FROM season_meta")
        self.assertFalse(season.launch(self.db, season.END + 5))
        self.assertFalse(season.started(self.db))

    def test_pay_from_fund_moves_money_exactly_once(self):
        total, fund, wallet = self.money(), self.fund(), self.wallet('1')
        self.assertEqual(season.pay_from_fund(self.db, C, '1', 7000, T0, 'k1', 'test'), 7000)
        self.assertEqual(season.pay_from_fund(self.db, C, '1', 7000, T0, 'k1', 'test'), 0)   # same key
        self.assertEqual((self.fund(), self.wallet('1'), self.money()), (fund - 7000, wallet + 7000, total))
        row = self.db.execute("SELECT kind,n FROM b11_fund WHERE kind='season'").fetchone()
        self.assertEqual(row, ('season', -7000))
        self.assertEqual(self.db.execute("SELECT kind,delta FROM b11_tx WHERE c=? AND u='1' ORDER BY id DESC", (C,)).fetchone(),
                         ('season', 7000))

    def test_fund_floor_halves_then_stops(self):
        self.assertEqual(season.scaled(10000, 3_000_000), 10000)
        self.assertEqual(season.scaled(10000, 2_999_999), 5000)
        self.assertEqual(season.scaled(10000, 1_999_999), 0)
        # Fund 2.5 M: the calendar gift is halved and the group hears it once.
        self.db.execute("INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?,'',?,'test',?,'cut')", (C, T0, -2_500_000))
        self.clear_posts()
        g = season.open_gift(self.db, C, '1', at(0))
        self.assertEqual((g['rub'], g['want']), (1500, 3000))
        season.tick(self.db, at(0, 13))
        season.tick(self.db, at(0, 14))
        self.assertEqual(sum('ниже 3 млн' in p for p in self.posts()), 1)
        # Below 2 M nothing more is paid, snowflakes still drop.
        self.db.execute("INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?,'',?,'test',?,'cut')", (C, T0, -600_000))
        g = season.open_gift(self.db, C, '2', at(0))
        self.assertEqual((g['rub'], g['snow']), (0, 15))
        season.tick(self.db, at(0, 15))
        self.assertEqual(sum('ниже 2 млн' in p for p in self.posts()), 1)

    def test_fund_pays_no_more_than_it_holds(self):
        fund = self.fund()
        self.db.execute("INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?,'',?,'test',?,'cut')", (C, T0, -(fund - 1000)))
        self.assertEqual(season.pay_from_fund(self.db, C, '1', 5000, T0, 'x', 'test', floor=False), 1000)
        self.assertEqual(self.fund(), 0)

    def test_overdue_debt_is_paid_first(self):
        self.db.execute('INSERT INTO overdue39(c,u,kind,ref,due,base,rest) VALUES(?,?,?,?,?,?,?)', (C, '3', 'tax', 1, T0, 5000, 5000))
        bank.log(self.db, C, '3', T0, 'test', self.wallet('3'), -self.wallet('3'), 'empty the wallet')
        total = self.money()
        season.open_gift(self.db, C, '3', at(0))
        self.assertEqual(self.wallet('3'), 0)              # 3 000 ₽ of the gift went to the tax debt
        self.assertEqual(self.money(), total)
        self.assertEqual(bank.first(self.db, "SELECT rest FROM overdue39 WHERE c=? AND u='3'", C), 2000)


class Ladder(unittest.TestCase):
    def steps(self, start):
        with closing(__import__('sqlite3').connect(':memory:')) as db:
            season.schema(db)
            db.execute("INSERT INTO season_meta VALUES('start',?)", (bank.midnight(start) + 3600,))
            return [s['step'] for s in season.ladder(db)], season.ladder(db)

    def test_full_and_compressed(self):
        self.assertEqual(self.steps('2026-12-26')[0], list(range(1, 15)))
        self.assertEqual(self.steps('2026-12-24')[0], list(range(1, 15)))
        steps, ladder = self.steps('2026-12-28')
        self.assertEqual(steps, [1, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14])     # the doc's example: 2 and 4 drop out
        self.assertEqual(ladder[-1]['rub'], 40000)
        self.assertEqual(len(self.steps('2027-01-03')[0]), 6)
        self.assertEqual(self.steps('2027-01-08')[0], [14])
        self.assertEqual(sum(s['rub'] for s in self.steps('2026-12-26')[1]), 203_000)

    def test_toy_odds(self):
        with patch.object(season.secrets, 'randbelow', side_effect=lambda n: n - 1):
            self.assertEqual(season.roll(), 'star')
            self.assertEqual(season.roll(rare=True), 'star')
        with patch.object(season.secrets, 'randbelow', return_value=0):
            self.assertEqual(season.roll(), 'ball')
            self.assertEqual(season.roll(rare=True), 'nutcracker')
        with patch.object(season.secrets, 'randbelow', return_value=749):
            self.assertEqual(season.TOYS[season.roll()][1], 'common')
        with patch.object(season.secrets, 'randbelow', return_value=969):
            self.assertEqual(season.TOYS[season.roll()][1], 'rare')
        with patch.object(season.secrets, 'randbelow', return_value=219):
            self.assertEqual(season.TOYS[season.roll(rare=True)][1], 'rare')

    def test_pass_table(self):
        self.assertEqual(season.PASS[-1]['xp'], 7500)
        self.assertEqual(sum(x['rub'] for x in season.PASS), 91_000)
        self.assertEqual(sum(1 for x in season.PASS if x['boost']), 6)
        self.assertEqual([season.level_of(x) for x in (0, 149, 150, 1500, 1749, 1750, 4000, 7499, 7500, 9999)],
                         [0, 0, 1, 10, 10, 11, 20, 29, 30, 30])


class Calendar(Base):
    def test_open_once_a_day_and_climb(self):
        total = self.money()
        g = season.open_gift(self.db, C, '1', at(0))
        self.assertEqual((g['step'], g['rub'], g['snow']), (1, 3000, 15))
        self.assertTrue(g['toy'])
        with self.assertRaisesRegex(ValueError, 'уже открыт'):
            season.open_gift(self.db, C, '1', at(0, 20))
        g = season.open_gift(self.db, C, '1', at(1))
        self.assertEqual((g['step'], g['rub']), (2, 4000))
        self.assertEqual(self.money(), total)
        view = season.calendar(self.db, C, '1', at(1))
        self.assertEqual((view['streak'], view['days'], view['active'], view['canOpen']), (2, 2, False, False))

    def test_rare_toy_on_step_seven_and_forty_thousand_after_fourteen(self):
        self.open_days('1', range(14))
        rows = self.db.execute("SELECT step,rub,toy FROM season_cal WHERE c=? AND u='1' ORDER BY d", (C,)).fetchall()
        self.assertEqual([r[0] for r in rows], list(range(1, 15)))
        self.assertEqual(sum(r[1] for r in rows), 203_000)
        for step, _, toy in rows:
            if step in (7, 14):
                self.assertIn(season.TOYS[toy][1], ('rare', 'legendary'))
        self.assertTrue(season.calendar(self.db, C, '1', at(13))['active'])

    def test_after_the_last_step_it_repeats(self):
        with patch.object(season, 'END', at(20, 23)):
            self.open_days('1', range(16))
            last = self.db.execute("SELECT step,rub,snow FROM season_cal WHERE c=? AND u='1' ORDER BY d DESC LIMIT 2", (C,)).fetchall()
        self.assertEqual(last, [(14, 40000, 80), (14, 40000, 80)])

    def test_miss_resets_without_charm(self):
        self.open_days('1', [0, 1, 2])
        g = season.open_gift(self.db, C, '1', at(4))           # day 3 missed
        self.assertEqual((g['step'], g['charm']), (1, False))

    def test_charm_forgives_one_miss(self):
        self.open_days('1', [0, 1, 2])
        for _ in range(30):
            season.snow(self.db, C, '1', at(2), 'test', 10, 'x', key=None)
        season.buy(self.db, C, '1', at(2), 'charm', 'nonce-charm-1')
        with self.assertRaisesRegex(ValueError, 'уже'):
            season.buy(self.db, C, '1', at(2), 'charm', 'nonce-charm-2')
        g = season.open_gift(self.db, C, '1', at(4))           # day 3 missed, the оберег is spent
        self.assertEqual((g['step'], g['charm'], g['rub']), (4, True, 6000))
        self.assertEqual(season.calendar(self.db, C, '1', at(4))['streak'], 4)
        g = season.open_gift(self.db, C, '1', at(6))           # a second miss: nothing left to forgive it
        self.assertEqual(g['step'], 1)

    def test_two_missed_days_reset_and_keep_the_charm(self):
        self.open_days('1', [0, 1])
        season.snow(self.db, C, '1', at(1), 'test', 300, 'x', key='gift')
        season.buy(self.db, C, '1', at(1), 'charm', 'nonce-charm-1')
        g = season.open_gift(self.db, C, '1', at(4))
        self.assertEqual((g['step'], g['charm']), (1, False))
        self.assertTrue(season.charm_ready(self.db, C, '1'))

    def test_compressed_season_reaches_forty_thousand_on_the_last_day(self):
        self.db.execute("UPDATE season_meta SET v=? WHERE k='start'", (bank.midnight('2026-12-28') + 3600,))
        self.open_days('1', range(2, 14))                       # 28.12 … 08.01 without a miss
        rows = self.db.execute("SELECT d,step,rub FROM season_cal WHERE c=? AND u='1' ORDER BY d", (C,)).fetchall()
        self.assertEqual(rows[-1], ('2027-01-08', 14, 40000))
        self.assertEqual(len(rows), 12)

    def test_closed_after_the_season(self):
        with self.assertRaisesRegex(ValueError, 'закрыт'):
            season.open_gift(self.db, C, '1', season.END + 10)


class Snowflakes(Base):
    def test_visit_once_a_day_through_the_daily_bonus(self):
        with patch('time.time', return_value=at(0)):
            bank.daily(self.db, C, '1', at(0))
            bank.daily(self.db, C, '1', at(0, 18))
        self.assertEqual(self.snow('1'), season.VISIT)
        # The old 2 000 ₽ bonus of the day is still paid.
        self.assertTrue(self.db.execute("SELECT 1 FROM b11_award WHERE c=? AND u='1' AND reason=?", (C, '2026-12-26daily')).fetchone())

    def test_matches_cap_and_pair_cap(self):
        t = at(0)
        for rev in range(6):                                      # the same pair, two-player games
            season.match(self.db, C, 'nard', rev, ['1', '2'], ['1'], t)
        counted = dict(self.db.execute("SELECT u,sum(counted) FROM season_match WHERE c=? GROUP BY u", (C,)))
        self.assertEqual(counted, {'1': 4, '2': 4})
        self.assertEqual(self.snow('1', 'game'), 4 * (season.MATCH_SNOW + season.WIN_SNOW))
        self.assertEqual(self.snow('2', 'game'), 4 * season.MATCH_SNOW)
        for rev in range(10, 22):                                 # three players: no pair cap, 12 a day in all
            season.match(self.db, C, 'uno', rev, ['1', '3', '4'], ['3'], t)
        self.assertEqual(bank.first(self.db, "SELECT sum(counted) FROM season_match WHERE c=? AND u='1'", C), 12)
        self.assertEqual(bank.first(self.db, "SELECT sum(counted) FROM season_match WHERE c=? AND u='3'", C), 12)
        # Repeated settlement of the same match does nothing.
        before = self.snow('3', 'game')
        season.match(self.db, C, 'uno', 10, ['1', '3', '4'], ['3'], t)
        self.assertEqual(self.snow('3', 'game'), before)
        # The next day the counters start again.
        season.match(self.db, C, 'uno', 99, ['1', '3'], ['1'], at(1))
        self.assertEqual(bank.first(self.db, "SELECT counted FROM season_match WHERE c=? AND u='1' AND rev=99", C), 1)

    def test_no_snowflakes_alone_and_no_win_against_the_dealer(self):
        season.match(self.db, C, 'poker', 1, ['1'], ['1'], at(0))
        self.assertEqual(self.snow('1', 'game'), 0)
        season.match(self.db, C, '21', 2, ['1', '2'], ['1', '2'], at(0))
        self.assertEqual(self.snow('1', 'game'), season.MATCH_SNOW)
        season.match(self.db, C, 'durak', 3, ['1', '2', '3'], ['1', '2', '3'], at(0))   # everyone "won": no winner
        self.assertEqual(self.snow('1', 'game'), 2 * season.MATCH_SNOW)

    def test_bets_one_per_thousand_capped(self):
        season.bet(self.db, C, '1', at(0), 1500, 'casino')
        season.bet(self.db, C, '1', at(0), 600, 'markets')
        self.assertEqual(self.snow('1', 'bet'), 2)
        season.bet(self.db, C, '1', at(0), 100_000, 'sport')
        self.assertEqual(self.snow('1', 'bet'), season.BET_CAP)
        self.assertEqual(bank.first(self.db, "SELECT coalesce(sum(n),0) FROM season_ev WHERE c=? AND u='1' AND metric='bettoys'", C), 102)
        season.bet(self.db, C, '1', at(1), 5000, 'casino')
        self.assertEqual(self.snow('1', 'bet'), season.BET_CAP + 5)

    def test_kassa_one_per_thousand_capped(self):
        season.kassa(self.db, C, '1', at(0), 2500)
        season.kassa(self.db, C, '1', at(0), 600)
        self.assertEqual(self.snow('1', 'kassa'), 3)
        season.kassa(self.db, C, '1', at(0), 90_000)
        self.assertEqual(self.snow('1', 'kassa'), season.KASSA_CAP)

    def test_tree_day_cap_per_player(self):
        self.assertEqual(season.hang(self.db, C, '1', at(0), 140), 140)
        self.assertEqual(season.hang(self.db, C, '1', at(0), 30), 10)
        self.assertEqual(season.hang(self.db, C, '1', at(0), 5), 0)
        self.assertEqual(season.hang(self.db, C, '1', at(1), 5), 5)
        self.assertEqual(season.tree_total(self.db, C), 155)

    def test_nothing_before_the_launch_or_after_the_end(self):
        season.match(self.db, C, 'uno', 1, ['1', '2'], ['1'], T0 - 60)
        season.bet(self.db, C, '1', season.END + 1, 5000, 'casino')
        self.assertEqual(self.snow('1', 'game'), 0)
        self.assertEqual(season.price(self.db, 10000, season.END + 1), 10000)
        self.assertEqual(season.price(self.db, 10000, season.END), 7000)


class Bets(Base):
    def test_bet_toys_and_the_tree(self):
        season.bet(self.db, C, '1', at(0), 100_000, 'sport')
        self.assertEqual(self.snow('1', 'bet'), season.BET_CAP)
        self.assertGreaterEqual(season.tree_total(self.db, C), 100)    # 1 toy per 1 000 ₽ (+ a task's toys)
        season.bet(self.db, C, '1', at(0), 100_000, 'sport')
        self.assertEqual(season.tree_total(self.db, C), season.TREE_DAY_CAP)

    def test_casino_round_through_the_casino(self):
        auth = lambda raw: ('room', raw, 'User ' + raw, '')
        with patch('time.time', return_value=at(0)):
            casino.transact(server.connect, auth, dict(auth='1', action='view'))
            v = casino.transact(server.connect, auth, dict(auth='1', action='slots', arg=5000, rev=0, rules=21))
        with closing(server.connect()) as db:
            self.assertEqual(bank.first(db, "SELECT sum(n) FROM season_snow WHERE c=? AND u='1' AND src='bet'", C), 5)
            self.assertEqual(bank.first(db, "SELECT sum(n) FROM season_ev WHERE c=? AND u='1' AND metric='casino'", C), 5000)


class Shop(Base):
    def give(self, u, n):
        season.snow(self.db, C, u, at(0), 'test', n, 'test', key='gift' + str(n))

    def test_rubles_from_the_fund(self):
        self.give('1', 250)
        total, fund = self.money(), self.fund()
        self.assertIn('1 000', season.buy(self.db, C, '1', at(0), 'rub', 'nonce-rub-0001'))
        self.assertEqual(season.buy(self.db, C, '1', at(0), 'rub', 'nonce-rub-0001'), 'Уже выполнено')
        self.assertEqual((self.snow('1'), self.fund(), self.money()), (150, fund - 1000, total))
        season.buy(self.db, C, '1', at(0), 'rub', 'nonce-rub-0002')
        with self.assertRaisesRegex(ValueError, 'снежинок'):
            season.buy(self.db, C, '1', at(0), 'rub', 'nonce-rub-0003')
        self.assertEqual(self.snow('1'), 50)

    def test_rubles_several_lots_at_once(self):
        self.give('1', 520)
        total, fund = self.money(), self.fund()
        self.assertIn('5 000', season.buy(self.db, C, '1', at(0), 'rub', 'nonce-rub-lots1', n=5))
        self.assertEqual((self.snow('1'), self.fund(), self.money()), (20, fund - 5000, total))
        for bad in (0, -2, 1.5, '3', 1001):
            with self.assertRaisesRegex(ValueError, 'количество'):
                season.buy(self.db, C, '1', at(0), 'rub', 'nonce-rub-bad' + str(bad).replace('.', ''), n=bad)
        self.give('1', 280)
        with self.assertRaisesRegex(ValueError, 'снежинок'):
            season.buy(self.db, C, '1', at(0), 'rub', 'nonce-rub-lots2', n=4)
        self.assertEqual((self.snow('1'), self.fund()), (300, fund - 5000))

    def test_rubles_closed_below_two_million(self):
        self.give('1', 250)
        self.db.execute("INSERT INTO b11_fund(c,u,t,kind,n,label) VALUES(?,'',?,'test',?,'cut')", (C, T0, -3_500_000))
        self.assertEqual(next(x for x in season.offer(self.db, C, '1', at(0)) if x['id'] == 'rub')['gives'], 0)
        with self.assertRaisesRegex(ValueError, 'Обмен закрыт'):
            season.buy(self.db, C, '1', at(0), 'rub', 'nonce-rub-0001')
        self.assertEqual(self.snow('1'), 250)

    def test_chest_and_cosmetics(self):
        self.give('1', 3000)
        self.assertIn('В сундучке', season.buy(self.db, C, '1', at(0), 'chest', 'nonce-chest-01'))
        season.buy(self.db, C, '1', at(0), 'chest', 'nonce-chest-02')
        self.assertEqual(len(self.toys('1', 'chest')), 2)
        season.buy(self.db, C, '1', at(0), 'frame', 'nonce-frame-01')
        with self.assertRaisesRegex(ValueError, 'Уже есть'):
            season.buy(self.db, C, '1', at(0), 'frame', 'nonce-frame-02')
        season.buy(self.db, C, '1', at(0), 'title', 'nonce-title-01')
        self.assertEqual(-bank.first(self.db, "SELECT sum(n) FROM season_snow WHERE c=? AND u='1' AND n<0", C), 240 + 400 + 1500)
        self.assertEqual(season.owned(self.db, C, '1'), ['frame', 'title'])
        with self.assertRaisesRegex(ValueError, 'Такого'):
            season.buy(self.db, C, '1', at(0), 'gold', 'nonce-gold-001')

    def test_garland_on_own_firm_one_at_a_time(self):
        self.give('1', 1000)
        self.give('2', 1000)
        business.buy(self.db, C, '1', 'coffee', at(0))
        bid = business.live(self.db, C, 'coffee')[0]['id']
        with self.assertRaisesRegex(ValueError, 'доля'):
            season.buy(self.db, C, '2', at(0), 'garland', 'nonce-garl-01', bid)
        season.buy(self.db, C, '1', at(0), 'garland', 'nonce-garl-02', bid)
        self.assertEqual(season.boost_pct(self.db, business.row(self.db, bid), at(1)), 25)
        with self.assertRaisesRegex(ValueError, 'уже работает'):
            season.buy(self.db, C, '1', at(1), 'garland', 'nonce-garl-03', bid)
        self.assertEqual(-bank.first(self.db, "SELECT sum(n) FROM season_snow WHERE c=? AND u='1' AND n<0", C), 300)   # the refused one took nothing
        season.buy(self.db, C, '1', at(3, 13), 'garland', 'nonce-garl-04', bid)   # the first one is over

    def test_debtor_buys_only_rubles_and_the_charm(self):
        self.give('1', 2000)
        self.db.execute('INSERT INTO overdue39(c,u,kind,ref,due,base,rest) VALUES(?,?,?,?,?,?,?)', (C, '1', 'tax', 1, T0, 500, 500))
        for item in ('chest', 'frame', 'garland'):
            with self.assertRaisesRegex(ValueError, 'просрочкой'):
                season.buy(self.db, C, '1', at(0), item, 'nonce-' + item + '-1', 1)
        shop = {x['id']: x for x in season.offer(self.db, C, '1', at(0))}
        self.assertFalse(shop['chest']['available'])
        self.assertTrue(shop['rub']['available'] and shop['charm']['available'])
        season.buy(self.db, C, '1', at(0), 'charm', 'nonce-charm-01')
        season.buy(self.db, C, '1', at(0), 'rub', 'nonce-rub-00001')
        self.assertEqual(bank.overdue(self.db, C, '1', at(0)), 0)    # the rubles paid the debt first


class Tasks(Base):
    tasks = True

    def make(self, u, t, **codes):
        season.make_tasks(self.db, C, u, t)
        for slot, tier in enumerate(season.TIERS):
            if tier in codes:
                code = codes[tier]
                self.db.execute('UPDATE season_task SET code=?,target=? WHERE c=? AND u=? AND d=? AND slot=?',
                                (code, season.TASKS[tier][code][2], C, u, bank.day(t), slot))

    def test_three_tiers_and_eligibility(self):
        seen = set()
        for n in range(12):
            t = at(n % 10, 10)
            self.db.execute('DELETE FROM season_task')
            season.make_tasks(self.db, C, '1', t)
            rows = self.db.execute("SELECT tier,code FROM season_task WHERE c=? AND u='1'", (C,)).fetchall()
            self.assertEqual([r[0] for r in rows], list(season.TIERS))
            seen |= {r[1] for r in rows}
        self.assertNotIn('biz', seen)                    # no share in any firm
        self.assertNotIn('biz', season.options(self.db, C, '1', at(0), 'hard'))
        business.buy(self.db, C, '1', 'coffee', at(0))
        self.assertIn('biz', season.options(self.db, C, '1', at(0), 'hard'))
        self.assertIn('tour2', season.options(self.db, C, '1', at(0, 21, 30), 'hard'))
        self.assertNotIn('tour2', season.options(self.db, C, '1', at(0, 22, 10), 'hard'))

    def test_the_first_visit_makes_the_tasks(self):
        economy.visit(self.db, C, '1', at(0))
        self.assertEqual(len(season.task_list(self.db, C, '1', at(0))['list']), 3)

    def test_progress_completion_and_bonus(self):
        t = at(0, 10)
        self.make('1', t, easy='play2', medium='games3', hard='win2')
        season.match(self.db, C, 'uno', 1, ['1', '2', '3'], ['1'], t)
        season.match(self.db, C, 'poker', 2, ['1', '2', '3'], ['1'], t)
        tasks = season.task_list(self.db, C, '1', t)['list']
        self.assertEqual([x['done'] for x in tasks], [True, False, True])
        self.assertEqual(tasks[1]['progress'], 2)
        before_xp = season.total_xp(self.db, C, '1')
        season.match(self.db, C, 'durak', 3, ['1', '2', '3'], ['2'], t)
        tasks = season.task_list(self.db, C, '1', t)
        self.assertTrue(tasks['allDone'])
        snow = 3 * season.MATCH_SNOW + 2 * season.WIN_SNOW + 40 + 60 + 90 + season.ALL_TASKS
        self.assertEqual(self.snow('1'), snow)
        self.assertEqual(len(self.toys('1', 'tasks')), 1)
        self.assertGreaterEqual(season.total_xp(self.db, C, '1') - before_xp, season.TASK_XP + season.MATCH_XP)
        # 3 toys a match and 5 a task on the tree.
        self.assertEqual(bank.first(self.db, "SELECT sum(n) FROM season_tree WHERE c=? AND u='1'", C), 3 * 3 + 3 * 5)
        # The bonus is paid once.
        season.match(self.db, C, 'nard', 4, ['1', '2', '3'], ['1'], t)
        self.assertEqual(len(self.toys('1', 'tasks')), 1)

    def test_wins_against_people_only_and_under_the_pair_cap(self):
        t = at(0, 10)
        self.make('1', t, hard='win2')
        season.match(self.db, C, '21', 1, ['1', '2'], ['1'], t)
        self.assertFalse(season.task_list(self.db, C, '1', t)['list'][2]['done'])
        for rev in range(2, 8):
            season.match(self.db, C, 'nard', rev, ['1', '2'], ['2'], t)      # the pair used up its 4 matches
        season.match(self.db, C, 'nard', 9, ['1', '2'], ['1'], t)
        self.assertEqual(season.task_list(self.db, C, '1', t)['list'][2]['progress'], 0)

    def test_reroll_once_and_new_baseline(self):
        t = at(0, 10)
        self.make('1', t, easy='play2')
        season.match(self.db, C, 'uno', 1, ['1', '2', '3'], [], t)
        msg = season.reroll(self.db, C, '1', t, 0)
        self.assertIn('Новое задание', msg)
        row = self.db.execute("SELECT code,rerolled FROM season_task WHERE c=? AND u='1' AND slot=0", (C,)).fetchone()
        self.assertNotEqual(row[0], 'play2')
        self.assertEqual(row[1], 1)
        with self.assertRaisesRegex(ValueError, 'уже использована'):
            season.reroll(self.db, C, '1', t, 1)
        self.assertEqual(season.task_list(self.db, C, '1', t)['list'][0]['progress'], 0)
        # Tomorrow there are new tasks and a new free reroll.
        season.reroll(self.db, C, '1', at(1, 10), 1)

    def test_chest_bet_tree_and_business_tasks(self):
        t = at(0, 10)
        business.buy(self.db, C, '1', 'coffee', T0)
        self.make('1', t, easy='chest', medium='bet1k', hard='biz')
        season.snow(self.db, C, '1', t, 'test', 500, 'x', key='g')
        season.buy(self.db, C, '1', t, 'chest', 'nonce-chest-01')
        season.bet(self.db, C, '1', t, 999, 'markets')
        self.assertFalse(season.task_list(self.db, C, '1', t)['list'][1]['done'])
        season.bet(self.db, C, '1', t, 1000, 'sport')
        bid = business.live(self.db, C, 'coffee')[0]['id']
        business.upgrade(self.db, C, '1', bid, t)
        self.assertTrue(season.task_list(self.db, C, '1', t)['allDone'])

    def test_tree_task(self):
        t = at(0, 10)
        self.make('1', t, medium='tree30')
        season.hang(self.db, C, '1', t, 29)
        self.assertFalse(season.task_list(self.db, C, '1', t)['list'][1]['done'])
        season.hang(self.db, C, '1', t, 1)
        self.assertTrue(season.task_list(self.db, C, '1', t)['list'][1]['done'])


class Pass(Base):
    def test_levels_rewards_and_boosts(self):
        total = self.money()
        season.xp(self.db, C, '1', at(0), 'test', 7500, 'all')
        title, rub, boosts = season.claim(self.db, C, '1', at(0))
        self.assertEqual((rub, boosts), (91_000, 6))
        self.assertEqual(self.money(), total)
        with self.assertRaisesRegex(ValueError, 'Новых наград'):
            season.claim(self.db, C, '1', at(0))
        rows = self.db.execute("SELECT pct,scope FROM season_boost WHERE c=? AND u='1' ORDER BY id", (C,)).fetchall()
        self.assertEqual(rows, [(25, 'firm'), (25, 'firm'), (35, 'firm'), (35, 'firm'), (50, 'firm'), (50, 'all')])

    def test_xp_from_snowflakes_and_partial_claim(self):
        season.snow(self.db, C, '1', at(0), 'test', 300, 'x', key='a')         # 150 xp from snowflakes
        state = season.pass_state(self.db, C, '1')
        self.assertEqual((state['xp'], state['level'], state['claimable']), (150, 1, [1]))
        title, rub, boosts = season.claim(self.db, C, '1', at(0))
        self.assertEqual((rub, boosts), (1000, 0))
        season.xp(self.db, C, '1', at(0), 'test', 600, 'b')
        title, rub, boosts = season.claim(self.db, C, '1', at(0))
        self.assertEqual((title, rub, boosts), ('Пропуск · уровни 2–5', 1000 * 3 + 2000, 1))

    def test_boost_activation(self):
        business.buy(self.db, C, '1', 'coffee', T0)
        business.buy(self.db, C, '2', 'coffee', T0)
        mine = business.live(self.db, C, 'coffee')[0]['id']
        theirs = business.live(self.db, C, 'coffee')[1]['id']
        season.xp(self.db, C, '1', at(0), 'test', 7500, 'all')
        season.claim(self.db, C, '1', at(0))
        ids = [i for i, in self.db.execute("SELECT id FROM season_boost WHERE c=? AND u='1' ORDER BY id", (C,))]
        with self.assertRaisesRegex(ValueError, 'доля'):
            season.activate(self.db, C, '1', at(0), ids[2], theirs)
        season.activate(self.db, C, '1', at(0), ids[2], mine)
        with self.assertRaisesRegex(ValueError, 'уже запущен'):
            season.activate(self.db, C, '1', at(0), ids[2], mine)
        self.assertEqual(season.boost_pct(self.db, business.row(self.db, mine), at(1), ['1']), 35)
        season.activate(self.db, C, '1', at(0), ids[0], mine)                  # weaker boost on the same firm
        self.assertEqual(season.boost_pct(self.db, business.row(self.db, mine), at(1), ['1']), 35)
        season.activate(self.db, C, '1', at(0), ids[5])                        # mega-boost: all my firms
        self.assertEqual(season.boost_pct(self.db, business.row(self.db, mine), at(1), ['1']), 50)
        self.assertEqual(season.boost_pct(self.db, business.row(self.db, theirs), at(1), ['2']), 0)
        self.assertEqual(season.boost_pct(self.db, business.row(self.db, mine), at(3, 13), ['1']), 0)
        # A started boost finishes its days after the season; an idle one can no longer start.
        with self.assertRaisesRegex(ValueError, 'до 8 января'):
            season.activate(self.db, C, '1', season.END + 5, ids[4], mine)
        season.activate(self.db, C, '1', season.END - 60, ids[3], mine)
        self.assertEqual(season.boost_pct(self.db, business.row(self.db, mine), season.END + 86400, ['1']), 35)
        states = {b['id']: b['state'] for b in season.boosts(self.db, C, '1', season.END + 10)}
        self.assertEqual(states[ids[4]], 'expired')


class Business(Base):
    def coffee_day(self, b, d, t):
        row = business.week_of(self.db, business.row(self.db, b), t)
        before = row['week_in']
        with patch.object(business, 'randbelow', side_effect=lambda n: 50 if n == 100 else 0):
            business.coffee_day(self.db, row, d, t)
        return business.row(self.db, b)['week_in'] - before

    def test_boosts_in_coffee_day(self):
        business.buy(self.db, C, '1', 'coffee', T0)
        bid = business.live(self.db, C, 'coffee')[0]['id']
        d = '2026-12-29'
        base = self.coffee_day(bid, d, at(3, 0))
        season.snow(self.db, C, '1', at(3), 'test', 300, 'x', key='g')
        season.buy(self.db, C, '1', at(3, 1), 'garland', 'nonce-garl-01', bid)
        boosted = self.coffee_day(bid, d, at(3, 2))
        self.assertEqual(boosted, base * 125 // 100)
        label = self.db.execute("SELECT label FROM biz_log WHERE biz=? AND kind='day' ORDER BY id DESC", (bid,)).fetchone()[0]
        self.assertIn('буст +25%', label)
        # The tree at 100%: every firm +20%, the stronger Гирлянда still wins on this firm.
        self.db.execute('INSERT INTO season_mark(c,pct,t,at,done) VALUES(?,?,?,?,1)', (C, 100, at(3, 1), None))
        self.assertEqual(self.coffee_day(bid, d, at(3, 3)), base * 125 // 100)
        self.assertEqual(self.coffee_day(bid, d, at(7, 3)), base * 120 // 100)
        self.assertEqual(self.coffee_day(bid, d, season.END + 60), base)

    def test_sale_upgrade_and_invested(self):
        total = self.money()
        business.buy(self.db, C, '1', 'coffee', T0)
        bid = business.live(self.db, C, 'coffee')[0]['id']
        card = business.card(self.db, business.row(self.db, bid), '1', at(0))
        self.assertEqual((card['next'][0], card['nextFull'], card['sale']['pct']), (14_700, 21_000, 30))
        self.assertEqual((card['branchCost'], card['branchFull']), (16_333, 23_333))
        invested, wallet = business.row(self.db, bid)['invested'], self.wallet('1')
        business.upgrade(self.db, C, '1', bid, at(0))
        self.assertEqual(self.wallet('1'), wallet - 14_700)
        self.assertEqual(business.row(self.db, bid)['invested'], invested + 14_700)
        self.assertEqual(self.money(), total)                       # the price went to the fund
        self.assertEqual(season.tree_total(self.db, C), 2)          # 1 toy per 5 000 ₽
        rules = business.view(self.db, C, '1', at(0))['rules']
        self.assertEqual(rules['sale']['pct'], 30)
        # After the season: full price.
        card = business.card(self.db, business.row(self.db, bid), '1', season.END + 1)
        self.assertEqual(card['next'][0], card['nextFull'])
        self.assertNotIn('sale', card)
        wallet = self.wallet('1')
        business.upgrade(self.db, C, '1', bid, season.END + 1)
        self.assertEqual(wallet - self.wallet('1'), card['next'][0])

    def test_sale_branch_old_and_new_price(self):
        business.buy(self.db, C, '1', 'coffee', T0)
        bid = business.live(self.db, C, 'coffee')[0]['id']
        wallet, invested = self.wallet('1'), business.row(self.db, bid)['invested']
        with self.assertRaisesRegex(ValueError, 'Цена'):
            business.act(self.db, C, '1', dict(op='branch', id=bid, zone=3, n=5000, requestId='request-branch-1'), at(0))
        business.act(self.db, C, '1', dict(op='branch', id=bid, zone=3, n=16_333, requestId='request-branch-2'), at(0))
        business.act(self.db, C, '1', dict(op='branch', id=bid, zone=4, n=23_333, requestId='request-branch-3'), at(0))
        self.assertEqual(wallet - self.wallet('1'), 2 * 16_333)       # an old page sending the full price pays the sale price
        self.assertEqual(business.row(self.db, bid)['invested'], invested + 2 * 16_333)
        self.assertEqual([n for n, in self.db.execute('SELECT cost FROM city_branch WHERE biz=?', (bid,))], [16_333, 16_333])
        with self.assertRaisesRegex(ValueError, 'Цена'):
            business.act(self.db, C, '1', dict(op='branch', id=bid, zone=5, n=16_333, requestId='request-branch-4'), season.END + 1)

    def paid_for_upgrades(self, t):
        return -bank.first(self.db, "SELECT coalesce(sum(delta),0) FROM b11_tx WHERE c=? AND t=? AND kind='biz' AND label LIKE '%улучшение%'", C, t)

    def test_co_owner_upgrade_proposed_on_sale_approved_after(self):
        business.found(self.db, C, 'store', {'1': 5000, '2': 5000}, T0)
        bid = business.live(self.db, C, 'store')[0]['id']
        full = business.levels('store', True)[1][0]
        business.act(self.db, C, '1', dict(op='upgrade', id=bid, level=1, myBp=5000, requestId='request-upgr-01'), at(0))
        dec = joint.info(self.db, C, '2', at(0))['decisions'][0]
        self.assertEqual(sum(v['cost'] for v in dec['voters']), full * 70 // 100)
        self.assertEqual(dec['sale']['pct'], 30)
        # Approved on the sale: discounted.
        business.act(self.db, C, '2', dict(op='resolve', proposal=dec['id'], yes=True, requestId='request-resv-01'), at(0, 13))
        self.assertEqual(self.paid_for_upgrades(at(0, 13)), full * 70 // 100)
        # The next level proposed on the sale and approved after the end costs the full price.
        full = business.levels('store', True)[2][0]
        business.act(self.db, C, '1', dict(op='upgrade', id=bid, level=2, myBp=5000, requestId='request-upgr-02'), season.END - 600)
        dec = joint.info(self.db, C, '2', season.END + 60)['decisions'][0]
        self.assertEqual(sum(v['cost'] for v in dec['voters']), full)
        self.assertIsNone(dec['sale'])
        invested = business.row(self.db, bid)['invested']
        business.act(self.db, C, '2', dict(op='resolve', proposal=dec['id'], yes=True, requestId='request-resv-02'), season.END + 60)
        self.assertEqual(self.paid_for_upgrades(season.END + 60), full)
        self.assertEqual(business.row(self.db, bid)['invested'], invested + full)
        self.assertEqual(business.row(self.db, bid)['level'], 3)

    def test_kassa_snowflakes_from_daily_income(self):
        business.buy(self.db, C, '1', 'office', T0)
        bid = business.live(self.db, C, 'office')[0]['id']
        self.db.execute('UPDATE biz SET kassa=? WHERE id=?', (70_000, bid))
        business.collect(self.db, business.row(self.db, bid), at(1, 0), auto=True)
        self.assertEqual(self.snow('1'), season.KASSA_CAP)


class Tree(Base):
    def activate_all(self):
        for u in '123':
            self.open_days(u, [0, 1, 2])

    def test_marks_rewards_and_posts(self):
        self.activate_all()                                # 1, 2 and 3 are active; 4 is not
        season.open_gift(self.db, C, '4', at(2))
        self.clear_posts()
        for i, u in enumerate(USERS * 6):                  # 24 × 150 = 3 600 toys, 600 a day from 29 December
            season.hang(self.db, C, u, at(3 + i // 4, 10), 150)
        marks = dict(self.db.execute('SELECT pct,at FROM season_mark WHERE c=?', (C,)))
        self.assertEqual(set(marks), {25, 50, 75, 100})
        self.assertEqual(marks[25], at(4, 21))             # reached on day 4 at 10:00: Happy hour that evening
        self.assertEqual(marks[50], bank.midnight(bank.day(at(5))))
        total, wallets = self.money(), {u: self.wallet(u) for u in USERS}
        season.tick(self.db, at(9, 12))
        season.tick(self.db, at(9, 13))
        for u in '123':
            self.assertEqual(self.wallet(u) - wallets[u], season.TREE_75 + season.TREE_100)
            self.assertIn('star', self.toys(u, 'tree'))
            self.assertEqual(len(self.toys(u, 'tree')), 2)
        self.assertEqual(self.wallet('4'), wallets['4'])
        self.assertEqual(self.toys('4', 'tree'), [])
        self.assertEqual(self.money(), total)
        top = dict(self.db.execute("SELECT u,n FROM season_snow WHERE c=? AND key='tree100top'", (C,)))
        self.assertEqual(sorted(top.values(), reverse=True), [300, 200, 100])
        posts = self.posts()
        self.assertEqual(sum('Ёлка клуба на 25%' in p for p in posts), 1)
        self.assertEqual(sum('Звезда на ёлке' in p for p in posts), 1)
        self.assertEqual(season.boost_pct(self.db, dict(c=C, id=999), at(9, 13)), season.TREE_BOOST)

    def test_happy_hour_cashback_and_double_snowflakes(self):
        self.activate_all()
        self.db.execute('INSERT INTO season_mark(c,pct,t,at,done) VALUES(?,?,?,?,1)', (C, 25, at(3, 10), at(3, 21)))
        season.bet(self.db, C, '1', at(3, 21, 10), 5000, 'casino')
        self.assertEqual(self.snow('1', 'bet'), 10)          # ×2 for the Happy hour
        season.casino_result(self.db, C, '1', at(3, 21, 10), 5000, 0)
        season.casino_result(self.db, C, '1', at(3, 21, 20), 100_000, 30_000)   # lost 70 000 in the hour
        season.casino_result(self.db, C, '2', at(3, 21, 30), 10_000, 2_000)     # lost 8 000
        season.casino_result(self.db, C, '3', at(3, 21, 40), 10_000, 25_000)    # won
        season.casino_result(self.db, C, '4', at(3, 21, 40), 10_000, 0)         # not active
        season.casino_result(self.db, C, '1', at(3, 22, 1), 10_000, 0)          # after the hour
        wallets = {u: self.wallet(u) for u in USERS}
        season.tick(self.db, at(3, 21, 59))
        self.assertEqual(self.wallet('1'), wallets['1'])
        season.tick(self.db, at(3, 22, 0))
        season.tick(self.db, at(3, 22, 1))
        got = {u: self.wallet(u) - wallets[u] for u in USERS}
        self.assertEqual(got, {'1': 10_000, '2': 1600, '3': 0, '4': 0})

    def test_happy_hour_doubles_the_bet_cap(self):
        self.db.execute('INSERT INTO season_mark(c,pct,t,at,done) VALUES(?,?,?,?,1)', (C, 25, at(3, 10), at(3, 21)))
        season.bet(self.db, C, '1', at(3, 21, 10), 100_000, 'casino')
        self.assertEqual(self.snow('1', 'bet'), 2 * season.BET_CAP)

    def test_mark_times(self):
        self.assertEqual(season.mark_at(25, at(0, 20, 59)), at(0, 21))
        self.assertEqual(season.mark_at(25, at(0, 21, 0)), at(1, 21))
        self.assertEqual(season.mark_at(50, at(0, 22, 59)), bank.midnight(bank.day(at(0))))
        self.assertEqual(season.mark_at(50, at(0, 23, 0)), bank.midnight(bank.day(at(1))))

    def test_double_tournament_bank(self):
        d = bank.day(at(1))
        self.db.execute('INSERT INTO season_mark(c,pct,t,at,done) VALUES(?,?,?,?,1)', (C, 50, at(0), bank.midnight(d)))
        for rev, (a, b, c_) in enumerate([('1', '2', '3'), ('2', '1', '3'), ('1', '3', '2')]):
            g = ('uno', 'poker', 'durak')[rev]
            tourney.record(self.db, C, g, rev + 1, ['1', '2', '3'], [[a], [b], [c_]], {u: 'User ' + u for u in USERS}, at(1, 21))
        total, fund = self.money(), self.fund()
        wallets = {u: self.wallet(u) for u in USERS}
        body = tourney.settle_day(self.db, C, d, at(1, 23, 1))
        self.assertEqual(sum(body['paid'].values()), 45_000)
        self.assertEqual(sum(body['extra'].values()), 45_000)
        self.assertEqual(sum(self.wallet(u) - wallets[u] for u in USERS), 90_000)
        self.assertEqual((self.fund(), self.money()), (fund - 90_000, total))
        self.assertIn('Ёлка клуба удвоила банк', self.posts()[-1])
        # Participation (3 matches) and podium snowflakes.
        rows = dict(self.db.execute("SELECT u,sum(n) FROM season_snow WHERE c=? AND src='tour' GROUP BY u", (C,)))
        self.assertEqual(sorted(rows.values(), reverse=True), [130, 90, 70])
        self.assertEqual(bank.first(self.db, "SELECT count(*) FROM season_match WHERE c=? AND counted=1", C), 9)

    def test_no_double_without_the_mark(self):
        d = bank.day(at(1))
        for rev, g in enumerate(('uno', 'poker')):
            tourney.record(self.db, C, g, rev + 1, ['1', '2', '3'], [['1'], ['2'], ['3']], {u: 'User ' + u for u in USERS}, at(1, 21))
        body = tourney.settle_day(self.db, C, d, at(1, 23, 1))
        self.assertEqual(body['extra'], {})


class End(Base):
    def test_burn_and_warnings(self):
        season.snow(self.db, C, '1', at(0), 'test', 500, 'x', key='g')
        season.snow(self.db, C, '2', at(0), 'test', 70, 'x', key='g')
        self.clear_posts()
        season.tick(self.db, bank.midnight('2027-01-07') + 11 * 3600)
        self.assertEqual(self.posts(), [])
        season.tick(self.db, bank.midnight('2027-01-07') + 12 * 3600)
        season.tick(self.db, bank.midnight('2027-01-07') + 18 * 3600)
        season.tick(self.db, bank.midnight('2027-01-08') + 12 * 3600)
        posts = self.posts()
        self.assertEqual(len(posts), 2)
        self.assertIn('До сгорания снежинок 36 ч', posts[0])
        self.assertIn('User 1 500 ❄', posts[0])
        season.tick(self.db, season.END)
        self.assertEqual(self.snow('1'), 500)
        season.tick(self.db, season.END + 1)
        season.tick(self.db, season.END + 60)
        self.assertEqual((self.snow('1'), self.snow('2')), (0, 0))
        self.assertEqual(sum('закончился' in p for p in self.posts()), 1)
        with self.assertRaisesRegex(ValueError, 'закрыт'):
            season.api(self.db, C, '1', dict(act='claim'), season.END + 60)

    def test_quiet_mode(self):
        self.db.execute("INSERT INTO club_quiet VALUES(?,'season')", (C,))
        self.clear_posts()
        season.tick(self.db, bank.midnight('2027-01-07') + 12 * 3600)
        self.assertEqual(self.posts(), [])


class NoMint(Base):
    def test_a_season_day_moves_money_only_out_of_the_fund(self):
        total = self.money()
        for u in '123':
            self.open_days(u, [0, 1, 2])
            season.snow(self.db, C, u, at(2), 'test', 1000, 'x', key='g')
            season.buy(self.db, C, u, at(2), 'rub', 'nonce-rub-' + u + '0001')
            season.xp(self.db, C, u, at(2), 'test', 2000, 'x')
            season.claim(self.db, C, u, at(2))
        paid = -bank.first(self.db, "SELECT coalesce(sum(n),0) FROM b11_fund WHERE c=? AND kind='season'", C)
        got = bank.first(self.db, "SELECT coalesce(sum(delta),0) FROM b11_tx WHERE c=? AND kind='season'", C)
        self.assertEqual(paid, got)
        self.assertGreater(paid, 0)
        self.assertEqual(self.money(), total)


class Api(Base):
    tasks = True

    def auth(self, raw):
        return ('room', raw, 'User ' + raw, '')

    def call(self, u, t, **a):
        with patch('time.time', return_value=t):
            return club.transact(server.connect, self.auth, dict(auth=u, k='home', **a))

    def test_home_block_and_hub(self):
        self.db.commit()
        home = self.call('1', at(0), op='view')
        self.assertEqual(home['season']['snow'], season.VISIT)
        self.assertTrue(home['season']['canOpen'])
        hub = self.call('1', at(0), op='season')['season']
        self.assertEqual(len(hub['calendar']['ladder']), 14)
        self.assertEqual(len(hub['tasks']['list']), 3)
        self.assertEqual(hub['pass']['level'], 0)
        self.assertEqual({x['id'] for x in hub['shop']}, set(season.SHOP))
        r = self.call('1', at(0), op='season', act='open')
        self.assertIn('Подарок дня', r['receipt'])
        self.assertEqual(r['season']['snow'], season.VISIT + 15)
        self.assertFalse(self.call('1', at(0), op='view')['season']['canOpen'])
        with self.assertRaisesRegex(ValueError, 'уже открыт'):
            self.call('1', at(0), op='season', act='open')
        with closing(server.connect()) as db, db:
            season.snow(db, C, '1', at(0), 'test', 200, 'test', key='gift')
        r = self.call('1', at(0), op='season', act='buy', item='chest', nonce='nonce-chest-0001')
        self.assertIn('В сундучке', r['receipt'])
        r = self.call('1', at(0), op='season', act='buy', item='chest', nonce='nonce-chest-0001')
        self.assertEqual(r['receipt'], 'Уже выполнено')
        with self.assertRaisesRegex(ValueError, 'Неизвестное'):
            self.call('1', at(0), op='season', act='steal')

    def test_home_card_gift_preview_and_firms(self):
        self.db.commit()
        self.assertEqual(self.call('1', at(0), op='view')['season']['gift'],
                         dict(step=1, rub=3000, snow=15, rare=False, tomorrow=False))
        self.call('1', at(0), op='season', act='open')
        self.assertEqual(self.call('1', at(0), op='view')['season']['gift'],
                         dict(step=2, rub=4000, snow=20, rare=False, tomorrow=True))
        self.assertEqual(self.call('1', at(1), op='view')['season']['gift']['step'], 2)
        self.assertEqual(self.call('1', at(0), op='season')['season']['firms'], [])
        with closing(server.connect()) as db, db:
            business.buy(db, C, '1', 'coffee', at(0))
            bid = business.live(db, C, 'coffee')[0]['id']
            season.snow(db, C, '1', at(0), 'test', 300, 'test', key='gift')
        firms = self.call('1', at(0), op='season')['season']['firms']
        self.assertEqual([(f['id'], f['kind'], f['boost']) for f in firms], [(bid, 'coffee', 0)])
        self.call('1', at(0), op='season', act='buy', item='garland', nonce='nonce-garl-0001', biz=bid)
        self.assertEqual(self.call('1', at(0), op='season')['season']['firms'][0]['boost'], 25)
        with closing(server.connect()) as db, db:
            season.snow(db, C, '1', at(0), 'test', 280, 'test', key='gift2')
        before = self.call('1', at(0), op='season')['season']['snow']
        r = self.call('1', at(0), op='season', act='buy', item='rub', nonce='nonce-rub-api-01', n=3)
        self.assertEqual((r['receipt'], r['season']['snow']), ('+3 000 ₽ из фонда', before - 300))

    def test_wallet_missions_page_shows_season_tasks(self):
        with closing(server.connect()) as db:
            self.assertEqual(len(bank.state(db, C, '1', at(0))['season']['tasks']['list']), 3)
            self.assertIsNone(bank.state(db, C, '1', season.END + 5)['season'])

    def test_before_the_launch_the_block_is_empty(self):
        self.db.execute('DELETE FROM season_meta')
        self.db.commit()
        self.assertIsNone(self.call('1', at(0), op='view')['season'])
        self.assertEqual(self.call('1', at(0), op='season'), dict(season=None))

    def test_table_match_through_the_club(self):
        with patch('time.time', return_value=at(0, 15)):
            for u in '12':
                club.transact(server.connect, self.auth, dict(auth=u, k='nard', op='view'))
            with closing(server.connect()) as db, db:
                bank.finish(db, C, {'1': 'User 1', '2': 'User 2'}, ['1', '2'], ['1'], 'nard', 7)
                bank.finish(db, C, {'1': 'User 1', '2': 'User 2'}, ['1', '2'], ['1'], 'nard', 7)
        with closing(server.connect()) as db:
            self.assertEqual(bank.first(db, "SELECT sum(n) FROM season_snow WHERE c=? AND u='1' AND src='game'", C),
                             season.MATCH_SNOW + season.WIN_SNOW)


if __name__ == '__main__':
    unittest.main()
