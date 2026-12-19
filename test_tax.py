"""Table commission and the weekly wealth tax. Run with python -m unittest test_tax."""
from contextlib import closing
from pathlib import Path
from unittest import TestCase
import sqlite3
import tempfile

import bank
import club
import sport

MONDAY = bank.week(1_800_000_000) + bank.WEEK  # a Monday 00:00 Moscow


class Tax(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = sqlite3.connect(Path(tmp.name) / "tax.sqlite")
        self.addCleanup(self.db.close)
        club.schema(self.db); sport.schema(self.db); bank.schema(self.db)
        self.w = bank.week(MONDAY + 3600)

    def give(self, u, n):
        bank.ensure(self.db, -1, u, 'P' + u)
        bank.log(self.db, -1, u, 0, 'award', n, n, 'test')

    def safe(self, u):
        return bank.first(self.db, 'SELECT safe FROM b11_user WHERE c=-1 AND u=?', u)

    def test_rake_on_winner_only(self):
        self.give('1', 0); self.give('2', 0)
        s = dict(k='durak', ps=['1', '2'], paid={'1': 2000, '2': 0}, stake=1000)
        club.rake_table(self.db, -1, s)
        self.assertEqual(s['paid'], {'1': 1960, '2': 0})
        self.assertEqual(s['rake11'], {'1': 40, '2': 0})
        self.assertEqual(bank.fund_total(self.db, -1), 40)

    def test_rake_never_turns_a_win_into_a_loss(self):
        self.assertEqual(bank.rake(1010, 1000), 10)
        self.assertEqual(bank.rake(1000, 1000), 0)
        self.assertEqual(bank.rake(500, 1000), 0)

    def test_tax_brackets(self):
        self.assertEqual(bank.wealth_tax(90_000), 0)
        self.assertEqual(bank.wealth_tax(150_000), 500)
        self.assertEqual(bank.wealth_tax(400_000), 2_000 + 2_000)

    def test_weekly_tax_once_and_from_next_week(self):
        self.give('1', 150_000); self.give('2', 50_000)
        bank.tax_week(self.db, MONDAY - 86400)          # first run only marks the week
        self.assertEqual(self.safe('1'), 150_000)
        bank.tax_week(self.db, MONDAY + 3600)
        bank.tax_week(self.db, MONDAY + 7200)           # same week: nothing more
        self.assertEqual(self.safe('1'), 149_500)
        self.assertEqual(self.safe('2'), 50_000)
        self.assertEqual(bank.fund_total(self.db, -1), 500)
        label = bank.first(self.db, "SELECT label FROM b11_tx WHERE u='1' AND kind='tax'")
        self.assertIn('Налог на богатство', label)

    def test_tax_counts_deposit_and_skips_loan(self):
        self.give('1', 10_000)
        self.db.execute("INSERT INTO vault_save VALUES(-1,'1',190000,?,0)", (MONDAY,))
        self.db.execute("INSERT INTO vault_loan VALUES(NULL,-1,'1',?,?,?,?,1600,40000,0,41000,1)",
                        (MONDAY, MONDAY, MONDAY + 7 * 86400, MONDAY + 7 * 86400))
        self.assertEqual(bank.taxable(self.db, -1, '1'), 160_000)
        bank.tax_week(self.db, MONDAY - 86400)
        bank.tax_week(self.db, MONDAY + 3600)
        # 1% of 60 000 = 600, all of it from the wallet (interest on the deposit may add a few rubles).
        self.assertEqual(bank.first(self.db, "SELECT sum(-delta) FROM b11_tx WHERE u='1' AND kind='tax'"), 600)
        self.assertEqual(bank.fund_total(self.db, -1), 600)

    def test_tax_takes_the_rest_from_deposit(self):
        self.give('1', 100)
        self.db.execute("INSERT INTO vault_save VALUES(-1,'1',199900,?,0)", (MONDAY + 3600,))
        bank.tax_week(self.db, MONDAY - 86400)
        bank.tax_week(self.db, MONDAY + 3600)
        self.assertEqual(self.safe('1'), 0)
        self.assertEqual(bank.first(self.db, "SELECT amount FROM vault_save WHERE u='1'"), 199_000)
        self.assertEqual(bank.fund_total(self.db, -1), 1_000)
