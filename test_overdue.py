"""Club 37 wealth tax on the whole capital and the overdue-debt rules. Run with python -m unittest test_overdue."""
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import bank
import club
import economy
import sport

C = -7
T = bank.midnight('2027-01-11') + 12 * 3600   # a Monday noon, Moscow
DAY = bank.DAY


class Base(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = db = sqlite3.connect(Path(tmp.name) / 'overdue.sqlite')
        self.addCleanup(db.close)
        club.schema(db); sport.schema(db); bank.schema(db)
        db.execute("""CREATE TABLE IF NOT EXISTS pm_bet(id INTEGER PRIMARY KEY,c INTEGER,u TEXT,n TEXT,kind TEXT,m TEXT,side INTEGER,
            stake INTEGER,odds REAL,t INTEGER,pay INTEGER,done INTEGER,nonce TEXT,UNIQUE(c,u,nonce))""")
        for u in '123':
            bank.ensure(db, C, u, 'P' + u)
        db.execute('INSERT INTO economy37(c,started,last_week) VALUES(?,?,?)', (C, T - 30 * DAY, bank.week(T) + bank.WEEK))
        db.execute('INSERT INTO b11_taxweek VALUES(?,?)', (C, bank.week(T) - bank.WEEK))
        self.set('1', 0); self.set('2', 0); self.set('3', 0)
        # Businesses and stocks are measured by business.py and stocks.py; here they are a fixed figure.
        self.assets = {}
        for p in (patch.object(bank, 'business', lambda db, c, u: (self.assets.get(u, 0), 0)),
                  patch.object(economy, 'credit_base', lambda db, c, u: 0)):
            p.start(); self.addCleanup(p.stop)

    def set(self, u, n):
        self.db.execute('UPDATE b11_user SET safe=? WHERE c=? AND u=?', (n, C, u))

    def give(self, u, n, t=T):
        bank.log(self.db, C, u, t, 'award', n, n, 'Доход')

    def safe(self, u):
        return bank.first(self.db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', C, u)

    def fund(self, kind=None):
        return bank.first(self.db, 'SELECT coalesce(sum(n),0) FROM b11_fund WHERE c=?' + (' AND kind=?' if kind else ''),
                          *([C, kind] if kind else [C]))

    def money(self):
        """Every ruble in the group: wallets, deposits and the fund (lent money sits with the borrower)."""
        return (bank.first(self.db, 'SELECT sum(safe) FROM b11_user WHERE c=?', C)
                + bank.first(self.db, 'SELECT coalesce(sum(amount),0) FROM vault_save WHERE c=?', C) + self.fund())


class Tax(Base):
    def park(self):
        """Player 1: 100 000 in the wallet, 150 000 on an open coupon, 100 000 on a forecast,
        50 000 at a poker table and 100 000 lent to player 2."""
        db = self.db
        self.set('1', 100_000)
        sid = db.execute("INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs) VALUES(?,'1',?,?,'n1',2,150000,'[]')",
                         (C, bank.week(T), T - DAY)).lastrowid
        db.execute('INSERT INTO fund12(id,own,gain,credit) VALUES(?,150000,0,0)', (sid,))
        db.execute("INSERT INTO pm_bet(c,u,kind,m,side,stake,t,nonce) VALUES(?,'1','own','m',1,100000,?,'f1')", (C, T - DAY))
        db.execute("INSERT INTO club_tables VALUES(?,'poker',?)", (C, json.dumps(dict(phase='game', ps=['1', '3'], stake=50000))))
        db.execute("""INSERT INTO peer12(c,lender,borrower,amount,bp,owed,status,due,bill)
            VALUES(?,'1','2',100000,0,100000,'live',?,?)""", (C, T + 6 * DAY, T + 7 * DAY))
        self.set('2', 100_000)

    def test_tax_base_is_the_whole_capital(self):
        self.park()
        # Before: only the wallet counted, so 100 000 was below the 300 000 exemption.
        self.assertEqual(bank.taxable(self.db, C, '1'), 500_000)
        self.assertEqual(bank.state(self.db, C, '1', T)['capital'], 500_000)
        self.assertEqual(bank.taxable(self.db, C, '2'), 0)       # borrowed money is not taxed
        bank.tax_week(self.db, T)
        self.assertEqual(self.safe('1'), 100_000 - 2_000)        # 1 % of 200 000 above the exemption
        self.assertEqual(self.fund('tax'), 2_000)
        bank.tax_week(self.db, T + 3600)                          # once a week
        self.assertEqual(self.fund('tax'), 2_000)

    def test_unpaid_tax_becomes_a_debt_collected_from_income(self):
        self.assets['1'] = 999_000                                # all in businesses, empty wallet
        self.db.execute("INSERT INTO vault_save VALUES(?,'1',1000,?,0)", (C, T))
        before = self.money()
        bank.tax_week(self.db, T)
        # 1 % of 700 000 = 7 000: the deposit gives 1 000, the other 6 000 is owed instead of being dropped.
        self.assertEqual(self.fund('tax'), 1_000)
        self.assertEqual(bank.overdue(self.db, C, '1', T), 6_000)
        self.assertEqual(bank.liabilities(self.db, C, '1'), 6_000)
        self.assertEqual(bank.state(self.db, C, '1', T)['capital_parts']['overdue'], -6_000)
        self.assertRaises(ValueError, bank.peer_action, self.db, C, '1', T, 'offer', 1000, dict(recipient='2', bp=0))
        self.give('1', 4_000, T + 60)
        bank.collect(self.db, T + 60)
        self.assertEqual((self.safe('1'), self.fund('tax')), (0, 5_000))
        bank.collect(self.db, T + DAY + 60)                       # a day later: 1 % of 2 000
        bank.collect(self.db, T + DAY + 120)
        self.assertEqual(bank.overdue(self.db, C, '1', T + DAY), 2_020)
        self.give('1', 10_000, T + DAY + 180)
        bank.collect(self.db, T + DAY + 180)
        self.assertEqual(bank.overdue(self.db, C, '1', T + DAY + 180), 0)
        self.assertEqual(self.safe('1'), 10_000 - 2_020)
        self.assertEqual((self.fund('tax'), self.fund('penalty')), (7_000, 20))
        self.assertEqual(self.money(), before + 14_000)
        self.assertTrue(bank.first(self.db, "SELECT done FROM overdue39 WHERE u='1'"))
        labels = [r[0] for r in self.db.execute("SELECT label FROM b11_tx WHERE u='1' AND kind IN ('tax','penalty')")]
        self.assertTrue(any(x.startswith('Долг по налогу') for x in labels))
        self.assertTrue(any(x.startswith('Пени за просрочку') for x in labels))


class Overdue(Base):
    def loan(self, principal=100_000, charge=105_000, due=T):
        return self.db.execute('INSERT INTO vault_loan VALUES(NULL,?,?,?,?,?,?,500,?,?,?,1)',
                               (C, '1', due - bank.WEEK, due - bank.WEEK, due, due, principal,
                                (charge - principal) * 10000 * bank.WEEK, charge)).lastrowid

    def test_bank_loan_keeps_costing_and_takes_the_deposit(self):
        i = self.loan()
        self.db.execute("INSERT INTO vault_save VALUES(?,'1',20000,?,0)", (C, T))
        bank.collect(self.db, T)
        bank.collect(self.db, T + 30)
        # 20 000 from the deposit: 5 000 interest to the fund, 85 000 of principal left; the 5 % fine is owed.
        self.assertEqual(bank.first(self.db, 'SELECT amount FROM vault_save WHERE u=?', '1'), 0)
        self.assertEqual(bank.first(self.db, 'SELECT charge FROM vault_loan WHERE id=?', i), 85_000)
        self.assertEqual(self.fund(), 5_000)
        self.assertEqual(bank.overdue(self.db, C, '1', T + 30), 85_000 + 5_250)
        # Blocked while overdue: new credit, deposit, lending, borrowing.
        v = bank.vault(self.db, C, '1', T + 30)
        for op in ('borrow', 'save'):
            with self.assertRaises(ValueError) as e:
                bank.change(self.db, C, '1', T + 30, op, 1000, v)
            self.assertEqual(str(e.exception), bank.OVERDUE_BLOCK)
        self.db.execute("INSERT INTO peer12(c,lender,borrower,amount,bp,owed,status,expires) VALUES(?,'2','1',1000,0,1000,'offer',?)",
                        (C, T + DAY))
        self.set('2', 5_000)
        deal = bank.first(self.db, "SELECT id FROM peer12 WHERE status='offer'")
        with self.assertRaises(ValueError):
            bank.peer_action(self.db, C, '1', T + 30, 'accept', 1000, dict(deal=deal, weekBill=bank.week(T + bank.WEEK - 1) + bank.WEEK))
        view = bank.state(self.db, C, '1', T + 30)
        self.assertEqual(view['overdue']['total'], 90_250)
        self.assertEqual(view['overdue']['debts'][0]['title'], 'кредит №' + str(i))
        self.assertEqual((view['lendable'], view['overdue']['dailyBP'], view['overdue']['cap']), (0, 100, 30))
        # Old rule: interest stopped at the due date, so an empty wallet kept the loan free forever.
        self.assertEqual(bank.loan(self.db, C, '1', T + 30 * DAY)['owed'], 85_000)
        bank.collect(self.db, T + 3 * DAY + 5)
        self.assertEqual(bank.overdue(self.db, C, '1', T + 3 * DAY + 5), 85_000 + 5_250 + 2_550)
        bank.collect(self.db, T + 3 * DAY + 50)                  # same day: nothing new
        self.assertEqual(bank.overdue(self.db, C, '1', T + 3 * DAY + 50), 92_800)
        before = self.money()
        self.give('1', 100_000, T + 3 * DAY + 60)                 # income goes to the overdue debt first
        bank.collect(self.db, T + 3 * DAY + 60)
        self.assertIsNone(bank.loan(self.db, C, '1', T + 3 * DAY + 60))
        self.assertEqual(self.safe('1'), 100_000 - 92_800)
        self.assertEqual((self.fund('interest'), self.fund('penalty')), (5_000, 7_800))
        self.assertEqual(self.money(), before + 100_000 - 85_000)     # repaid principal leaves the economy, as before
        self.assertEqual(bank.overdue(self.db, C, '1', T + 40 * DAY), 0)

    def test_fines_are_capped(self):
        self.loan()
        for d in range(0, 61, 3):
            bank.collect(self.db, T + d * DAY)
        self.assertEqual(bank.first(self.db, 'SELECT fine FROM overdue39'), 105_000 * 30 // 100)
        self.assertEqual(bank.overdue(self.db, C, '1', T + 60 * DAY), 105_000 + 31_500)

    def test_peer_loan_is_paid_to_the_lender_from_income(self):
        self.set('1', 0); self.set('2', 0)
        self.db.execute("""INSERT INTO peer12(c,lender,borrower,amount,bp,owed,status,due,bill)
            VALUES(?,'2','1',50000,500,52500,'live',?,?)""", (C, T - DAY, T))
        i = bank.first(self.db, 'SELECT id FROM peer12')
        bank.collect(self.db, T)
        self.assertEqual(bank.overdue(self.db, C, '1', T), 52_500 + 2_625)
        self.assertRaises(ValueError, bank.peer_action, self.db, C, '1', T, 'offer', 100, dict(recipient='3', bp=0))
        self.give('1', 30_000, T + 60)
        bank.collect(self.db, T + 60)
        self.assertEqual((self.safe('1'), self.safe('2')), (0, 30_000))
        self.assertEqual(bank.first(self.db, 'SELECT owed FROM peer12 WHERE id=?', i), 22_500)
        bank.collect(self.db, T + 2 * DAY)                        # 2 days × 1 % of 22 500
        self.give('1', 40_000, T + 2 * DAY + 60)
        bank.collect(self.db, T + 2 * DAY + 60)
        bank.collect(self.db, T + 2 * DAY + 90)
        self.assertEqual(self.safe('2'), 52_500)
        self.assertEqual(bank.first(self.db, 'SELECT status FROM peer12 WHERE id=?', i), 'settled')
        self.assertEqual(self.fund('penalty'), 2_625 + 450)
        self.assertEqual(self.safe('1'), 70_000 - 52_500 - 3_075)
        self.assertEqual(bank.overdue(self.db, C, '1', T + 9 * DAY), 0)
        self.assertEqual(bank.first(self.db, "SELECT count(*) FROM b11_tx WHERE u='2' AND kind='received'"), 2)

    def test_legacy_fine_is_not_charged_twice(self):
        i = self.loan()
        self.db.execute("INSERT INTO collections37 VALUES(?,'bank',?)", (C, i))
        bank.collect(self.db, T)
        self.assertEqual(bank.overdue(self.db, C, '1', T), 105_000)

    def test_economy_wrapper(self):
        self.loan()
        self.give('1', 200_000)
        economy.collect_debt(self.db, C, '1', T)
        self.assertEqual(self.safe('1'), 200_000 - 105_000 - 5_250)
        self.assertEqual(bank.overdue(self.db, C, '1', T), 0)


class SpendingFirst(Base):
    def test_debt_is_taken_before_a_table_buy_in(self):
        self.assets['1'] = 999_000
        bank.tax_week(self.db, T)                                  # 7 000 owed, wallet empty
        self.give('1', 10_000, T + 60)                             # income lands before the next collection
        self.db.execute("CREATE TABLE IF NOT EXISTS rooms(key TEXT PRIMARY KEY,chat INTEGER UNIQUE,state TEXT NOT NULL)")
        self.db.execute("INSERT INTO rooms VALUES('room',?,'{}')", (C,))
        self.db.commit()
        path = self.db.execute('PRAGMA database_list').fetchone()[2]
        connect = lambda: sqlite3.connect(path)
        call = lambda op, **x: club.transact(connect, lambda raw: ('room', '1', 'P1', ''), dict(auth='x', k='poker', op=op, **x))
        with patch('time.time', return_value=T + 120):
            v = call('view')
            v = call('join', rev=v['rev'])
            v = call('stake', rev=v['rev'], n=10000)
            with self.assertRaisesRegex(ValueError, 'Не хватает'):
                call('ready', rev=v['rev'])
        # The wallet held 12 000 (income and the visit bonus), enough for the buy-in without the debt.
        # The failed attempt changes nothing; the next collection takes the debt.
        self.assertEqual(self.safe('1'), 12_000)
        bank.collect(self.db, T + 180)
        self.assertEqual(bank.overdue(self.db, C, '1', T + 180), 0)
        self.assertLess(self.safe('1'), 10_000)
        self.assertEqual(bank.overdue(self.db, C, '1', T + 120), 0)


if __name__ == '__main__':
    import unittest
    unittest.main()
