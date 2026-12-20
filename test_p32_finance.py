"""Isolated play-money finance regressions. No network or production data."""
import asyncio
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import bank
import business
import stocks
import sport


NOW = 1_798_000_000
CLUB = 42
USER = 'alice'
CODE = 'TEST'


class Finance(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'finance.sqlite'
        self.db = self.connect()
        self.addCleanup(self.db.close)
        sport.schema(self.db)
        bank.schema(self.db)
        stocks.schema(self.db)
        business.schema(self.db)
        for u in ('alice', 'bob', 'carol'):
            bank.ensure(self.db, CLUB, u, u)
            bank.log(self.db, CLUB, u, NOW, 'award', 100_000, 100_000, 'Fixture only')
        stocks.acct(self.db, CLUB, USER)
        self.db.execute('UPDATE inv_acct SET rub=1000000,usd=100000 WHERE c=? AND u=?', (CLUB, USER))
        self.db.commit()
        self.addCleanup(patch.stopall)
        patch.object(stocks, 'INST', {CODE: dict(name='Fixture', cat='ru', cur='RUB', lot=1,
                                                kind='share', board='TQBR')}).start()
        patch.object(stocks, 'Q', {}).start()
        patch.object(stocks, 'fx', (Decimal('100'), 'fixture', NOW)).start()
        patch.object(stocks, 'now_ts', return_value=NOW).start()
        patch.object(business, 'post').start()
        stocks.publish(CODE, stocks.to_px(100), NOW - 5, stocks.to_px(98))

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def account(self):
        cols = ('rub', 'usd', 'rub_hold', 'usd_hold', 'tax_base', 'deposited', 'realized', 'rev')
        return dict(zip(cols, self.db.execute('SELECT ' + ','.join(cols) + ' FROM inv_acct WHERE c=? AND u=?', (CLUB, USER)).fetchone()))

    def place(self, side='buy', kind='limit', q=10, target=100):
        with self.db:
            stocks.place(self.db, CLUB, USER, self.account(),
                         dict(code=CODE, side=side, kind=kind, q=q, target=stocks.to_px(target)), NOW - 2)
        return stocks.order_rows(self.db, "status='open'")[-1]

    def quote(self, px=100, t=NOW - 1):
        stocks.publish(CODE, stocks.to_px(px), t)
        return stocks.Q[CODE]

    def test_limit_reserve_and_buy_exact_cash_and_fee(self):
        initial = self.account()
        order = self.place()
        cost = 100_000
        commission = stocks.fee(cost)
        self.assertEqual(order['hold'], cost + commission)
        self.assertEqual(self.account()['rub'], initial['rub'])
        self.assertEqual(self.account()['rub_hold'], cost + commission)
        self.assertFalse(stocks.ready(order, stocks.Q[CODE], NOW))
        self.quote()
        self.assertEqual(stocks.sweep(self.connect, NOW), 1)
        result = self.account()
        self.assertEqual(result['rub'], initial['rub'] - cost - commission)
        self.assertEqual(result['rub_hold'], 0)
        self.assertEqual(result['rev'], initial['rev'] + 1)
        self.assertEqual(stocks.positions(self.db, CLUB, USER)[CODE]['cost'], cost + commission)
        self.assertEqual(stocks.sweep(self.connect, NOW), 0)
        with self.db:
            self.assertFalse(stocks.fill(self.db, order, stocks.Q[CODE], NOW))
        self.assertEqual(self.account(), result)

    def test_cancel_releases_only_once_even_with_other_reservations(self):
        a = self.place(q=3)
        b = self.place(q=2)
        with self.db:
            self.assertTrue(stocks.close(self.db, a, 'cancel'))
            self.assertFalse(stocks.close(self.db, a, 'cancel'))
        self.assertEqual(self.account()['rub_hold'], b['hold'])
        self.assertEqual(stocks.order_rows(self.db, 'id=?', (a['id'],))[0]['status'], 'cancel')
        self.assertEqual(self.account()['rub'], 1_000_000)

    def test_sell_cannot_exceed_unreserved_holding(self):
        with self.db:
            self.db.execute('INSERT INTO inv_pos VALUES(?,?,?,?,?,?)', (CLUB, USER, CODE, 5, 50_000, NOW))
        self.place(side='sell', q=3)
        with self.assertRaisesRegex(ValueError, 'Недостаточно бумаг'):
            self.place(side='sell', q=3)
        self.assertEqual(stocks.locked(self.db, CLUB, USER, CODE), 3)
        self.quote()
        self.assertEqual(stocks.sweep(self.connect, NOW), 1)
        self.assertEqual(stocks.positions(self.db, CLUB, USER)[CODE]['q'], 2)

    def test_market_order_does_not_spend_other_reserved_cash(self):
        other = self.place(q=90)
        order = self.place(kind='market', q=5)
        self.quote(px=300)
        self.assertEqual(stocks.sweep(self.connect, NOW), 1)
        self.assertEqual(stocks.order_rows(self.db, 'id=?', (order['id'],))[0]['status'], 'cancel')
        self.assertEqual(self.account()['rub_hold'], other['hold'])
        self.assertEqual(self.account()['rub'], 1_000_000)
        self.assertEqual(stocks.positions(self.db, CLUB, USER), {})

    def test_missing_stale_quiet_and_future_quote_never_fill(self):
        order = self.place()
        self.assertFalse(stocks.ready(order, None, NOW))
        self.quote()
        self.assertEqual(stocks.quote_view(CODE)[10:13], ['Мосбиржа ISS', NOW, True])
        self.assertFalse(stocks.ready(order, stocks.Q[CODE], NOW + stocks.FRESH))
        stocks.quiet(CODE, stocks.to_px(98))
        self.assertFalse(stocks.ready(order, stocks.Q[CODE], NOW))
        self.assertFalse(stocks.quote_view(CODE)[12])
        self.assertEqual(stocks.sweep(self.connect, NOW), 0)
        stocks.publish(CODE, stocks.to_px(1), NOW + 1)
        self.assertEqual(stocks.mark(stocks.Q[CODE]), stocks.to_px(100))
        self.assertEqual(self.account()['rub_hold'], order['hold'])
        self.assertEqual(stocks.trade_time({'SYSTIME': '2026-12-20 12:00:00'}), 0)

    def test_kraken_uses_exchange_trade_time_not_ticker_poll(self):
        class Response:
            def __init__(self, value):
                self.value = value
            async def __aenter__(self):
                return self
            async def __aexit__(self, *exc):
                return False
            def raise_for_status(self):
                pass
            async def json(self):
                return self.value

        class Session:
            fail_trades = False
            def get(self, url, params=None):
                if url.endswith('/Ticker'):
                    # A ticker may advertise a last price but has no trade timestamp.
                    return Response({"error": [], "result": {"XXBTZUSD": {
                        "c": ["101"], "o": "98", "v": ["1", "3"]}}})
                if self.fail_trades:
                    return Response({"error": ["Unavailable"]})
                return Response({"error": [], "result": {
                    "XXBTZUSD": [["100", "0.1", NOW-60.2, "b", "l", ""]], "last": "123"}})

        session = Session()
        with patch.object(stocks, 'kraken_pairs', {"XXBTZUSD": "BTC"}), patch.object(stocks.asyncio, 'sleep'):
            asyncio.run(stocks.kraken(session))
            self.assertEqual(stocks.Q['BTC']['t'], NOW-61)
            self.assertEqual(stocks.Q['BTC']['px'], stocks.to_px(100))
            session.fail_trades = True
            asyncio.run(stocks.kraken(session))
        self.assertFalse(stocks.Q['BTC']['tradable'])
        self.assertEqual(stocks.Q['BTC']['t'], NOW-61)

    def test_usd_orders_wait_for_exchange_rate(self):
        stocks.INST[CODE]['cur'] = 'USD'
        with patch.object(stocks, 'fx', None):
            with self.assertRaisesRegex(ValueError, 'курс ЦБ'):
                self.place(q=1)
        with patch.object(stocks, 'fx', (Decimal('100'), 'fixture', NOW-10)):
            order = self.place(q=1)
        self.quote()
        with patch.object(stocks, 'fx', None):
            self.assertEqual(stocks.sweep(self.connect, NOW), 0)
        self.assertEqual(self.account()['usd_hold'], order['hold'])
        self.assertEqual(stocks.order_rows(self.db, 'id=?', (order['id'],))[0]['status'], 'open')
        self.assertEqual(stocks.sweep(self.connect, NOW), 1)
        self.assertEqual(self.account()['usd_hold'], 0)

    def test_source_error_preserves_last_confirmed_price_but_stops_fills(self):
        order = self.place()
        quote = self.quote()
        stocks.unavailable(CODE)
        self.assertEqual(stocks.Q[CODE]['t'], quote['t'])
        self.assertEqual(stocks.Q[CODE]['seen'], quote['seen'])
        self.assertEqual(stocks.Q[CODE]['px'], quote['px'])
        self.assertFalse(stocks.ready(order, stocks.Q[CODE], NOW))
        self.assertEqual(stocks.sweep(self.connect, NOW), 0)
        self.assertEqual(self.account()['rub_hold'], order['hold'])

    def test_loan_and_savings_rate_spreads(self):
        v = bank.vault(self.db, CLUB, USER, NOW)
        rate = v['bp']
        with self.db:
            bank.change(self.db, CLUB, USER, NOW, 'borrow', 10_000,
                        dict(bp=rate, weekBill=v['weekBill']))
        loan = bank.loan(self.db, CLUB, USER, NOW + bank.WEEK)
        self.assertEqual(loan['bp'], rate + 150)
        self.assertEqual(loan['owed'], 10_000 + (10_000 * (rate + 150) * bank.WEEK + bank.DEN // 2) // bank.DEN)
        with self.db:
            self.db.execute('INSERT INTO vault_save VALUES(?,?,?,?,?)', (CLUB, 'bob', 100_000, NOW, 0))
            before = bank.first(self.db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', CLUB, 'bob')
            bank.accrue(self.db, CLUB, 'bob', NOW + bank.DAY)
        after = bank.first(self.db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', CLUB, 'bob')
        self.assertEqual(after - before, 100_000 * (rate - 150) * bank.DAY // bank.DEN)

    def test_repayment_calendar_keeps_due_and_auto_collection_distinct(self):
        v = bank.vault(self.db, CLUB, USER, NOW)
        with self.db:
            bank.change(self.db, CLUB, USER, NOW, 'borrow', 10_000,
                        dict(bp=v['bp'],weekBill=v['weekBill']))
            self.db.execute("INSERT INTO peer12(c,lender,borrower,amount,bp,owed,status,expires,due,bill) VALUES(?,?,?,?,?,?,'live',?,?,?)",
                            (CLUB, USER,'bob',2000,500,2100,NOW,NOW+3600,NOW+7200))
        state=bank.state(self.db,CLUB,USER,NOW)
        self.assertEqual(state['capital'],max(0,sum(state['capital_parts'].values())))
        cal=state['repayment']
        self.assertEqual([x['direction'] for x in cal],['in','out'])
        self.assertEqual(cal[0]['amount'],2100)
        self.assertEqual(cal[1]['now'],10000)
        self.assertGreater(cal[1]['amount'],cal[1]['now'])
        self.assertEqual(cal[1]['bill'],v['weekBill'])
        self.assertGreater(cal[1]['bill'],cal[1]['due'])
        self.assertEqual(bank.repayment_schedule({},dict(deals=[]),NOW),[])

    def test_fx_missing_does_not_replace_good_snapshot_or_benchmark(self):
        stocks.INST[CODE]['cur']='USD'
        self.db.execute('INSERT INTO inv_pos VALUES(?,?,?,?,?,?)',(CLUB,USER,CODE,2,19000,NOW))
        today=bank.day(NOW)
        self.db.execute('INSERT INTO inv_snap VALUES(?,?,?,?)',(CLUB,USER,today,1234567))
        self.db.commit()
        with patch.object(stocks,'fx',None), self.db:
            state=stocks.account(self.db,CLUB,USER,USER,{'op':'view'},NOW)
            self.assertFalse(state['valuation']['complete'])
            self.assertTrue(state['valuation']['fx_missing'])
            self.assertEqual(state['snaps'][-1][1],1234567)
            self.assertEqual(state['ranking'],[])
            self.assertIsNone(state['benchmark'])
            self.assertEqual(self.account()['usd'],100000)
        with patch.object(stocks,'fx',(Decimal('100'),'fixture',NOW-10)), self.db:
            state=stocks.account(self.db,CLUB,USER,USER,{'op':'view'},NOW)
            self.assertTrue(state['valuation']['complete'])
            self.assertEqual(state['snaps'][-1][1],1_000_000+100_000*100+2*10000*100)

    def test_missing_quote_uses_cost_without_claiming_reliable_performance(self):
        pos={CODE:dict(q=1,cost=12000)}
        stocks.Q.clear()
        self.assertEqual(stocks.holding_value(CODE,pos[CODE]),12000)
        self.assertEqual(stocks.valuation32(pos,0,NOW)['missing'],[CODE])
        self.assertFalse(stocks.valuation32(pos,0,NOW)['complete'])
        self.assertFalse(stocks.valuation32({},100,NOW+4*86400)['complete'])

    def test_fund_league_not_restored(self):
        root=Path(__file__).parent
        for name in ('club.html','stocks.html','business.html','stocks.py','business.py'):
            self.assertNotIn('лига фондов',(root/name).read_text().lower())

    def test_valid_business_share_transfer_and_replay(self):
        with self.db:
            bid = business.found(self.db, CLUB, 'coffee', {USER: 10000}, NOW)
            business.offer(self.db, CLUB, USER, bid, 'bob', 25, 10_000, NOW)
        oid = bank.first(self.db, 'SELECT id FROM biz_offer WHERE biz=?', bid)
        with self.db:
            business.answer(self.db, CLUB, 'bob', oid, True, NOW)
        self.assertEqual(business.holders(self.db, bid), {USER: 7500, 'bob': 2500})
        self.assertEqual(bank.first(self.db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', CLUB, USER), 110_000)
        self.assertEqual(bank.first(self.db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', CLUB, 'bob'), 90_000)
        with self.assertRaises(ValueError), self.db:
            business.answer(self.db, CLUB, 'bob', oid, True, NOW)
        self.assertEqual(sum(business.holders(self.db, bid).values()), 10_000)

    def test_business_rejects_bad_shares_and_rolls_back_partial_payment(self):
        with self.assertRaises(ValueError), self.db:
            business.found(self.db, CLUB, 'coffee', {USER: 10000, 'bob': 1}, NOW)
        self.assertEqual(bank.first(self.db, 'SELECT count(*) FROM biz'), 0)
        with self.db:
            bid = business.found(self.db, CLUB, 'coffee', {USER: 10000}, NOW)
            business.offer(self.db, CLUB, USER, bid, 'bob', 20, 10_000, NOW)
        oid = bank.first(self.db, 'SELECT id FROM biz_offer WHERE biz=?', bid)
        original = bank.log
        def fail_credit(db, c, u, t, kind, n, delta, label, *args, **kwargs):
            if u == USER:
                raise ValueError('Injected failure')
            return original(db, c, u, t, kind, n, delta, label, *args, **kwargs)
        with patch.object(bank, 'log', side_effect=fail_credit):
            with self.assertRaisesRegex(ValueError, 'Injected failure'), self.db:
                business.answer(self.db, CLUB, 'bob', oid, True, NOW)
        self.assertEqual(business.holders(self.db, bid), {USER: 10000})
        self.assertEqual(bank.first(self.db, 'SELECT safe FROM b11_user WHERE c=? AND u=?', CLUB, 'bob'), 100_000)
        self.assertEqual(bank.first(self.db, 'SELECT status FROM biz_offer WHERE id=?', oid), 'open')


if __name__ == '__main__':
    unittest.main()
