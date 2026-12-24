"""P28 Invest broker account. Run with python -m unittest test_stocks."""
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import TestCase, mock
import asyncio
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
        self.clock = int(time.time())
        self.enterContext(mock.patch.object(stocks, 'now_ts', side_effect=lambda: self.clock))
        # Tomorrow's rate is already in, so a run in the CBR afternoon window does not pause conversion.
        stocks.fx = (Decimal('80'), (datetime.fromtimestamp(self.clock, stocks.MSK) + timedelta(days=1)).strftime('%d.%m.%Y'), self.clock)
        self.t = int(time.time()) - 600
        self.share('SBER', 300, lot=10)
        self.rev = self.act()['rev']

    def share(self, code, price, lot=1, t=None, cur='RUB', **kw):
        stocks.INST[code] = dict(code=code, name=code, cat='ru' if cur == 'RUB' else 'us', cur=cur, lot=lot, kind=kw.pop('kind', 'share'),
                                 board='TQBR' if cur == 'RUB' else 'US', **kw.pop('info', {}))
        self.trade(code, P(price), t or self.t, P(price), **kw)

    def trade(self, code, px, t, *args, **kw):
        # A printed trade must have occurred by the time the feed publishes it.
        self.clock = max(self.clock, t)
        stocks.publish(code, px, t, *args, **kw)

    def act(self, op='view', **b):
        with closing(self.connect()) as db, db:
            b = dict(b, op=op)
            if op != 'view':
                b['rev'] = self.rev
            a = stocks.account(db, 1, '1', 'A', b, self.clock)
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
        self.trade('SBER', P(310), int(time.time()) + 1)       # the next printed trade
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
        self.trade('SBER', P(295), now + 1); stocks.sweep(self.connect, now + 2)
        self.assertEqual(self.act()['positions'], {})
        self.trade('SBER', P(289), now + 3); stocks.sweep(self.connect, now + 4)
        a = self.act()
        self.assertEqual(a['positions']['SBER']['q'], 100)
        a = self.act('order', code='SBER', side='sell', kind='stop', q=100, target=P(280))
        self.assertRaises(ValueError, self.act, 'order', code='SBER', side='sell', kind='market', q=10)  # all shares are in the stop
        self.trade('SBER', P(279), now + 10); stocks.sweep(self.connect, now + 11)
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
        self.trade('AAPL', P(201), int(time.time()) + 1); stocks.sweep(self.connect, int(time.time()) + 2)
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
        self.trade('SBER', P(300), now + 1); stocks.sweep(self.connect, now + 2)
        self.act()  # Read the revision after the buy filled.
        self.act('order', code='SBER', side='sell', kind='market', q=100)
        self.trade('SBER', P(400), now + 3); stocks.sweep(self.connect, now + 4)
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
        self.trade('SU1', P(1000), now + 1); stocks.sweep(self.connect, now + 2)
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
        self.trade('NVDA', P(500), now + 1); stocks.sweep(self.connect, now + 2)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE inv_pos SET since=since-5*86400")
            db.execute("UPDATE inv_tx SET t=t-5*86400 WHERE kind='buy'")
            stocks.us_events(db, 'NVDA', {'splits': {'1': dict(date=now - 86400, numerator=10, denominator=1)},
                                          'dividends': {'2': dict(date=now - 3600, amount=0.01)}}, now)
        a = self.act()
        self.assertEqual(a['positions']['NVDA']['q'], 10)
        self.assertTrue(any(h['label'].startswith('Дивиденды') for h in a['history']))

    # ---- corporate events: only units held at the ex-date count
    def deal(self, code, side, q, px, t):
        self.trade(code, P(px), t)
        self.act('order', code=code, side=side, kind='market', q=q)
        self.trade(code, P(px), t + 1); stocks.sweep(self.connect, t + 2)
        return self.act()

    def dollars(self, code, px):
        self.share(code, px, cur='USD')
        self.act('deposit', amount=100_000)
        self.act('fx', side='buy', usd=100_000)                   # $1000

    def events(self, code, now, **ev):
        with closing(self.connect()) as db, db:
            stocks.us_events(db, code, ev, now)
        return self.act()

    def test_split_ignores_shares_bought_after_ex_date(self):
        self.dollars('NVDA', 500)
        t0 = self.clock
        self.deal('NVDA', 'buy', 1, 500, t0 + 10)
        ex = t0 + 100
        self.deal('NVDA', 'buy', 5, 50, ex + 50)                   # at the post-split price, before the feed reports the split
        split = {'1': dict(date=ex, numerator=10, denominator=1)}
        a = self.events('NVDA', ex + 100, splits=split)
        self.assertEqual(a['positions']['NVDA']['q'], 15)          # 1 → 10, plus 5 bought later; not 6 × 10
        self.assertEqual(self.events('NVDA', ex + 200, splits=split)['positions']['NVDA']['q'], 15)   # once only

    def test_reverse_split_and_seller_after_ex_date(self):
        self.dollars('PENNY', 1)
        t0 = self.clock
        self.deal('PENNY', 'buy', 10, 1, t0 + 10)
        ex = t0 + 100
        self.deal('PENNY', 'buy', 3, 10, ex + 50)
        a = self.events('PENNY', ex + 100, splits={'1': dict(date=ex, numerator=1, denominator=10)})
        self.assertEqual(a['positions']['PENNY']['q'], 4)          # 10 → 1, plus 3 bought later; not 13 // 10
        # A forward split already sold at the new price: the split units still arrive.
        self.share('ACME', 100, cur='USD')
        self.deal('ACME', 'buy', 2, 100, ex + 60)
        ex2 = ex + 200
        a = self.deal('ACME', 'sell', 2, 50, ex2 + 10)
        self.assertNotIn('ACME', a['positions'])
        a = self.events('ACME', ex2 + 100, splits={'1': dict(date=ex2, numerator=2, denominator=1)})
        self.assertEqual(a['positions']['ACME']['q'], 2)

    def test_us_dividend_paid_on_holding_at_ex_date(self):
        self.dollars('KO', 60)
        t0 = self.clock
        self.deal('KO', 'buy', 2, 60, t0 + 10)
        self.share('PEP', 100, cur='USD')
        self.deal('PEP', 'buy', 2, 100, t0 + 20)
        ex = t0 + 100
        self.deal('KO', 'buy', 5, 60, ex + 10)                     # too late for this dividend
        before = self.act()['usd']
        self.deal('PEP', 'sell', 2, 100, ex + 20)                  # sold after the ex-date: still owed
        sold = self.act()['usd']
        self.events('KO', ex + 100, dividends={'1': dict(date=ex, amount=1)})
        a = self.events('PEP', ex + 100, dividends={'1': dict(date=ex, amount=1)})
        net = 100 - 100 * stocks.NDFL // 100
        self.assertEqual(a['usd'] - sold, 4 * net)                 # 2 KO + 2 PEP at $1, not 7 KO
        self.assertGreater(sold, before)
        self.assertEqual(self.events('KO', ex + 200, dividends={'1': dict(date=ex, amount=1)})['usd'], a['usd'])

    def test_dividend_before_a_processed_split_uses_old_units(self):
        self.dollars('NVDA', 500)
        t0 = self.clock
        self.deal('NVDA', 'buy', 1, 500, t0 + 10)
        exd, exs = t0 + 100, t0 + 200
        self.events('NVDA', exs + 10, splits={'1': dict(date=exs, numerator=10, denominator=1)})
        usd = self.act()['usd']
        a = self.events('NVDA', exs + 20, dividends={'1': dict(date=exd, amount=1)})
        self.assertEqual(a['usd'] - usd, 100 - 100 * stocks.NDFL // 100)   # one share held on the dividend date

    def test_price_gap_holds_us_fills_until_events_are_checked(self):
        self.addCleanup(stocks.ca_suspect.clear); self.addCleanup(stocks.ca_checked.clear); self.addCleanup(stocks.ca_sig.clear)
        self.dollars('NVDA', 500)
        t0 = self.clock
        self.deal('NVDA', 'buy', 1, 500, t0 + 10)
        stocks.note_gap('NVDA', P(50), P(500), P(500), t0 + 20)    # the feed prints a split-sized gap
        self.clock = t0 + 25
        self.act('order', code='NVDA', side='sell', kind='market', q=1)
        self.trade('NVDA', P(50), t0 + 30); stocks.sweep(self.connect, t0 + 31)
        self.assertEqual(self.act()['positions']['NVDA']['q'], 1)  # not sold before the split is known
        stocks.note_gap('NVDA', P(51), P(500), P(50), t0 + 40)      # same gap again: nothing new
        self.assertEqual(stocks.ca_suspect['NVDA'], t0 + 20)

        class Resp:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def json(self, content_type=None):
                return {'chart': {'result': [{'events': {'splits': {'1': dict(date=t0 + 15, numerator=10, denominator=1)}}}]}}
        session = mock.Mock(get=mock.Mock(return_value=Resp()))
        self.clock = t0 + 50
        asyncio.run(stocks.check_events(session, self.connect, 'NVDA'))
        self.assertTrue(stocks.ca_clear('NVDA', t0 + 50))
        self.trade('NVDA', P(50), t0 + 60); stocks.sweep(self.connect, t0 + 61)
        a = self.act()
        self.assertEqual(a['positions']['NVDA']['q'], 9)           # 10 after the split, 1 sold

    def test_russian_dividend_is_credited_at_registry_date(self):
        self.act('deposit', amount=100_000)
        t0 = self.clock
        day = datetime.fromtimestamp(t0 + 2 * 86400, stocks.MSK).date().isoformat()
        ex = stocks.day_ts(day)
        self.deal('SBER', 'buy', 100, 300, t0 + 10)
        self.deal('SBER', 'buy', 50, 300, ex + 10)                 # after the registry date
        future = datetime.fromtimestamp(ex + 9 * 86400, stocks.MSK).date().isoformat()
        data = {'dividends': {'columns': ['secid', 'registryclosedate', 'value', 'currencyid'],
                              'data': [['SBER', day, 33.3, 'RUB'], ['SBER', future, 40, 'RUB']]}}
        rub = self.act()['rub']
        self.clock = ex + 100
        with mock.patch.object(stocks, 'moex_get', mock.AsyncMock(return_value=data)):
            asyncio.run(stocks.check_events(None, self.connect, 'SBER'))
            asyncio.run(stocks.check_events(None, self.connect, 'SBER'))   # once only
        a = self.act()
        gross = 100 * 3330
        self.assertEqual(a['rub'] - rub, gross - gross * stocks.NDFL // 100)
        self.assertTrue(any(h['label'].startswith('Дивиденды') and h['code'] == 'SBER' for h in a['history']))
        self.assertIn(future, [x['day'] for x in a['dividends']])

    # ---- CBR rate: no window at the old rate after the next one is published
    def wednesday(self, hh, mm):
        d = datetime.fromtimestamp(self.clock, stocks.MSK) + timedelta(days=1)
        d += timedelta(days=(2 - d.weekday()) % 7)
        return int(d.replace(hour=hh, minute=mm, second=0, microsecond=0).timestamp())

    def test_cbr_polled_every_five_minutes_around_publication(self):
        wed = self.wednesday(15, 35)
        self.assertEqual(stocks.fx_interval(wed), 300)
        self.assertEqual(stocks.fx_interval(self.wednesday(14, 0)), 300)
        self.assertEqual(stocks.fx_interval(self.wednesday(17, 0)), 3600)
        self.assertEqual(stocks.fx_interval(self.wednesday(11, 0)), 3600)
        self.assertEqual(stocks.fx_interval(wed + 3 * 86400), 3600)          # Saturday: nothing is published

    def test_conversion_waits_for_the_new_rate_after_publication_time(self):
        self.act('deposit', amount=100_000)
        wed = self.wednesday(15, 40)
        today = datetime.fromtimestamp(wed, stocks.MSK)
        self.clock = wed
        stocks.fx = (Decimal('80'), today.strftime('%d.%m.%Y'), wed - 7200)  # today's rate, fetched at 13:40
        with self.assertRaises(ValueError):
            self.act('fx', side='buy', usd=10_000)
        self.clock = wed - 3600                                             # 14:40: the old rate is still the latest
        self.act('fx', side='buy', usd=10_000)
        self.clock = wed
        stocks.fx = (Decimal('81'), (today + timedelta(days=1)).strftime('%d.%m.%Y'), wed)  # tomorrow's rate is in
        a = self.act('fx', side='sell', usd=10_000)
        self.assertEqual(a['history'][0]['px'], P(81))
        self.clock = self.wednesday(18, 0)                                  # nothing published by 17:00: trade at the last rate
        stocks.fx = (Decimal('81'), today.strftime('%d.%m.%Y'), self.clock - 60)
        self.act('fx', side='buy', usd=10_000)

    def test_cbr_keeps_the_newest_rate(self):
        def xml(day, value):
            return (f'<?xml version="1.0" encoding="windows-1251"?><ValCurs Date="{day}" name="Foreign Currency Market"><Valute ID="R01235"><NumCode>840</NumCode>'
                    f'<CharCode>USD</CharCode><Nominal>1</Nominal><Name>Доллар США</Name><Value>{value}</Value></Valute></ValCurs>').encode('cp1251')

        class Resp:
            def __init__(self, body): self.body = body
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            def raise_for_status(self): pass
            async def read(self): return self.body
        now = datetime.now(stocks.MSK)
        tomorrow, today = (now + timedelta(days=1)).strftime('%d.%m.%Y'), now.strftime('%d.%m.%Y')
        stocks.fx = None
        asyncio.run(stocks.cbr(mock.Mock(get=mock.Mock(return_value=Resp(xml(tomorrow, '81,5000'))))))
        self.assertEqual(stocks.fx[:2], (Decimal('81.5'), tomorrow))
        asyncio.run(stocks.cbr(mock.Mock(get=mock.Mock(return_value=Resp(xml(today, '80,0000'))))))
        self.assertEqual(stocks.fx[:2], (Decimal('81.5'), tomorrow))        # a stale copy does not roll it back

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

    def test_retired_tournament(self):
        self.assertNotIn('league', self.act())
        for op in ('join22', 'long22', 'exit22'):
            with self.assertRaises(ValueError):
                self.act(op)
