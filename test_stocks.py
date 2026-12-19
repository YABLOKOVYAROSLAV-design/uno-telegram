"""P28 Invest broker account. Run with python -m unittest test_stocks."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest import TestCase
import json
import sqlite3
import tempfile
import time

import bank
import club
import sport
import stocks

P = stocks.to_px


class Broker(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'x.sqlite'
        self.connect = lambda: sqlite3.connect(self.path)
        with closing(self.connect()) as db, db:
            club.schema(db); sport.schema(db); bank.schema(db); stocks.schema(db)
            bank.ensure(db, 1, '1', 'A')
            bank.log(db, 1, '1', 0, 'award', 1_000_000, 1_000_000, 'test')
        stocks.INST.clear(); stocks.Q.clear()
        self.addCleanup(stocks.Q.clear); self.addCleanup(stocks.INST.clear)
        stocks.fx = (Decimal('80'), '19.12.2026', time.time())
        self.t = int(time.time()) - 600
        self.share('SBER', 300, lot=10)
        self.rev = self.act()['rev']

    def share(self, code, price, lot=1, t=None, cur='RUB', **kw):
        stocks.INST[code] = dict(code=code, name=code, cat='ru' if cur == 'RUB' else 'us', cur=cur, lot=lot, kind=kw.pop('kind', 'share'),
                                 board='TQBR' if cur == 'RUB' else 'US', **kw.pop('info', {}))
        stocks.publish(code, P(price), t or self.t, P(price), **kw)

    def act(self, op='view', **b):
        with closing(self.connect()) as db, db:
            b = dict(b, op=op)
            if op != 'view':
                b['rev'] = self.rev
            a = stocks.account(db, 1, '1', 'A', b, int(time.time()))
            self.rev = a['rev']
            return a

    def wallet(self):
        with closing(self.connect()) as db:
            return bank.first(db, "SELECT safe FROM b11_user WHERE c=1 AND u='1'")

    def fund(self):
        with closing(self.connect()) as db:
            return bank.fund_total(db, 1)

    def test_deposit_and_withdraw(self):
        w = self.wallet()
        a = self.act('deposit', amount=100_000)
        self.assertEqual((a['rub'], self.wallet()), (10_000_000, w - 100_000))
        a = self.act('withdraw', amount=40_000)
        self.assertEqual((a['rub'], self.wallet()), (6_000_000, w - 60_000))
        self.assertRaises(ValueError, self.act, 'withdraw', amount=70_000)

    def test_market_order_waits_for_the_next_trade(self):
        self.act('deposit', amount=100_000)
        a = self.act('order', code='SBER', side='buy', kind='market', q=100)
        self.assertEqual(len([o for o in a['orders'] if o['status'] == 'open']), 1)
        self.assertGreater(a['rub_hold'], 0)
        stocks.sweep(self.connect)                                  # no trade after the order yet
        self.assertEqual(self.act()['positions'], {})
        stocks.publish('SBER', P(310), int(time.time()) + 1)       # the next printed trade
        stocks.sweep(self.connect, int(time.time()) + 2)
        a = self.act()
        cost = 100 * 31000
        self.assertEqual(a['positions']['SBER']['q'], 100)
        self.assertEqual(a['rub'], 10_000_000 - cost - stocks.fee(cost))
        self.assertEqual(a['rub_hold'], 0)
        self.assertEqual(a['history'][0]['kind'], 'buy')

    def test_lot_and_cap(self):
        self.act('deposit', amount=900_000)
        self.assertRaises(ValueError, self.act, 'order', code='SBER', side='buy', kind='market', q=15)
        self.assertRaises(ValueError, self.act, 'order', code='SBER', side='buy', kind='market', q=2000)  # 600 000 > cap

    def test_limit_hold_cancel_and_stop(self):
        self.act('deposit', amount=100_000)
        a = self.act('order', code='SBER', side='buy', kind='limit', q=100, target=P(290))
        hold = 100 * 29000; hold += stocks.fee(hold)
        self.assertEqual(a['rub_hold'], hold)
        oid = a['orders'][0]['id']
        a = self.act('cancel', id=oid)
        self.assertEqual(a['rub_hold'], 0)
        self.act('order', code='SBER', side='buy', kind='limit', q=100, target=P(290))
        now = int(time.time())
        stocks.publish('SBER', P(295), now + 1); stocks.sweep(self.connect, now + 2)
        self.assertEqual(self.act()['positions'], {})
        stocks.publish('SBER', P(289), now + 3); stocks.sweep(self.connect, now + 4)
        a = self.act()
        self.assertEqual(a['positions']['SBER']['q'], 100)
        a = self.act('order', code='SBER', side='sell', kind='stop', q=100, target=P(280))
        self.assertRaises(ValueError, self.act, 'order', code='SBER', side='sell', kind='market', q=10)  # all shares are in the stop
        stocks.publish('SBER', P(279), now + 10); stocks.sweep(self.connect, now + 11)
        a = self.act()
        self.assertEqual(a['positions'], {})
        self.assertLess(a['realized'], 0)
        self.assertGreater(self.fund(), 0)

    def test_dollars_and_us_share(self):
        self.share('AAPL', 200, cur='USD')
        self.act('deposit', amount=100_000)
        self.assertRaises(ValueError, self.act, 'order', code='AAPL', side='buy', kind='market', q=1)
        a = self.act('fx', side='buy', usd=50_000)                 # $500
        self.assertEqual(a['usd'], 50_000)
        self.assertEqual(a['rub'], 10_000_000 - 4_000_000 - (4_000_000 * 50 // 10000 + 1))
        self.act('order', code='AAPL', side='buy', kind='market', q=2)
        stocks.publish('AAPL', P(201), int(time.time()) + 1); stocks.sweep(self.connect, int(time.time()) + 2)
        a = self.act()
        self.assertEqual(a['positions']['AAPL']['q'], 2)
        self.assertEqual(a['usd'], 50_000 - 40_200 - stocks.fee(40_200))

    def test_portfolio_counts_in_capital_and_tax(self):
        with closing(self.connect()) as db:
            before = bank.taxable(db, 1, '1')
        self.act('deposit', amount=900_000)
        with closing(self.connect()) as db:
            self.assertEqual(bank.ingame(db, 1, '1')['invest'], 900_000)
            self.assertEqual(bank.taxable(db, 1, '1'), before)
            self.assertEqual(bank.state(db, 1, '1', int(time.time()))['ingame']['invest'], 900_000)

    def test_profit_pays_income_tax_on_withdrawal(self):
        self.act('deposit', amount=100_000)
        self.act('order', code='SBER', side='buy', kind='market', q=100)
        now = int(time.time())
        stocks.publish('SBER', P(300), now + 1); stocks.sweep(self.connect, now + 2)
        self.act('order', code='SBER', side='sell', kind='market', q=100)
        stocks.publish('SBER', P(400), now + 3); stocks.sweep(self.connect, now + 4)
        a = self.act()
        profit = a['tax_base']
        self.assertGreater(profit, 900_000)
        before, n = self.wallet(), a['rub'] // 100
        self.act('withdraw', amount=n)
        tax = -(-min(n * 100, profit) * 13 // 10000)
        self.assertEqual(self.wallet() - before, n - tax)

    def test_bond_coupon_and_redemption(self):
        self.share('SU1', 1000, kind='bond', nkd=P(10), info=dict(face=1000))
        self.act('deposit', amount=100_000)
        self.act('order', code='SU1', side='buy', kind='market', q=10)
        now = int(time.time())
        stocks.publish('SU1', P(1000), now + 1); stocks.sweep(self.connect, now + 2)
        self.assertEqual(self.act()['positions']['SU1']['q'], 10)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE inv_pos SET since=since-5*86400")
            today = time.strftime('%Y-%m-%d', time.gmtime(now + 3 * 3600))
            data = {'coupons': {'columns': ['coupondate', 'recorddate', 'value_rub'], 'data': [[today, today, 35.5]]},
                    'amortizations': {'columns': ['amortdate', 'value_rub'], 'data': [[today, 1000]]}}
            stocks.bond_events(db, 'SU1', data, now + 10)
            stocks.bond_events(db, 'SU1', data, now + 20)       # once only
        a = self.act()
        self.assertEqual(a['positions'], {})
        kinds = [h['label'] for h in a['history'][:2]]
        self.assertTrue(any(k.startswith('Купон') for k in kinds) and any(k.startswith('Погашение') for k in kinds))

    def test_us_split_and_dividend(self):
        self.share('NVDA', 500, cur='USD')
        self.act('deposit', amount=100_000)
        self.act('fx', side='buy', usd=100_000)
        self.act('order', code='NVDA', side='buy', kind='market', q=1)
        now = int(time.time())
        stocks.publish('NVDA', P(500), now + 1); stocks.sweep(self.connect, now + 2)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE inv_pos SET since=since-5*86400")
            stocks.us_events(db, 'NVDA', {'splits': {'1': dict(date=now - 86400, numerator=10, denominator=1)},
                                          'dividends': {'2': dict(date=now - 3600, amount=0.01)}}, now)
        a = self.act()
        self.assertEqual(a['positions']['NVDA']['q'], 10)
        self.assertTrue(any(h['label'].startswith('Дивиденды') for h in a['history']))

    def test_migration_from_first_exchange(self):
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO stock_real VALUES(1,'2',?)", (json.dumps(dict(positions={'SBER': dict(q=5, cost=1500, contract=''),
                                                                                             'BTC': dict(q=10**7, cost=4000, contract='')},
                                                                              rev=3, history=[], realized=0)),))
            bank.ensure(db, 1, '2', 'B')
            a = stocks.account(db, 1, '2', 'B', {}, int(time.time()))
        self.assertEqual(a['positions']['SBER'], dict(q=5, cost=150_000, since=a['positions']['SBER']['since']))
        self.assertEqual(a['positions']['BTC']['cost'], 5_000)       # 4 000 ₽ at 80 ₽ = $50.00
        self.assertEqual(a['deposited'], 550_000)

    def test_league_and_liquidation(self):
        initial=self.wallet()
        now=int(time.time())
        self.act('join22',team='North')
        self.assertRaises(ValueError,self.act,'join22',team='South')
        self.assertRaises(ValueError,self.act,'long22',code='SBER',leverage=2)
        self.share('SBER',300,t=now)
        self.act('long22',code='SBER',leverage=2)
        self.share('SBER',330,t=now+1)
        self.assertEqual(self.act()['league']['me']['value'],120000)
        self.share('SBER',150,t=now+2)
        stocks.sweep(self.connect,now+3)
        me=self.act()['league']['me']
        self.assertEqual((me['cash'],me['code']),(0,None))
        self.assertEqual(self.wallet(),initial)

    def test_club_fund(self):
        now=int(time.time())
        self.share('SBER',300,t=now)
        self.act('join22',team='A & B')
        self.act('long22',code='SBER',leverage=1)
        self.share('SBER',330,t=now+1)
        self.act('exit22',code='SBER')
        with closing(self.connect()) as db,db:
            other=stocks.account(db,1,'2','Alice',{},now)
            both=stocks.account(db,1,'2','Alice',dict(op='join22',team='A & B',rev=other['rev']),now)
            self.assertEqual(both['league']['teams'][0]['pct'],5)
            self.assertIsNone(stocks.league_view22(db,2,'2',now)['me'])
            self.assertIsNone(stocks.league_view22(db,1,'2',now+604800)['me'])
