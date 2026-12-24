"""Ёлочный базар (Новогодний сезон, волна 2). Run with python -m unittest test_bazaar."""
import unittest

import bank
import bazaar
import business
import season
from test_season import Base, C, at

DAY0 = 13000 * 10 // 10


class Bazaar(Base):
    def setUp(self):
        super().setUp()
        self.now = at(0, 15)
        bazaar.ensure(self.db, C)
        self.ids = [i for i, in self.db.execute('SELECT id FROM season_stall WHERE c=? ORDER BY slot', (C,))]

    def act(self, u, do, t=None, **kw):
        out = season.api(self.db, C, u, dict(act='bazaar', do=do, **kw), self.now if t is None else t)
        return out['receipt']

    def view(self, u='1', t=None):
        return bazaar.view(self.db, C, u, self.now if t is None else t)

    def tick(self, t):
        season.tick(self.db, t)

    def income(self, u):
        return bank.first(self.db, "SELECT coalesce(sum(delta),0) FROM b11_tx WHERE c=? AND u=? AND kind='biz' AND delta>0 AND label LIKE 'Базар%спрос%'", C, u)

    def shares(self, sid):
        return bazaar.holders(self.db, sid)


class Stalls(Bazaar):
    def test_view_before_buying(self):
        v = self.view()
        self.assertEqual([(s['name'], s['zone'], s['status'], s['price']) for s in v['stalls']],
                         [('Базар у Пруда', 'Набережная', 'free', 150000), ('Базар на Площади', 'Центр', 'free', 150000),
                          ('Базар в Парке', 'Спальный', 'free', 150000)])
        self.assertEqual(len(v['demand']), 14)
        self.assertEqual([d['demand'] for d in v['demand']], [1.0, 1.1, 1.2, 1.4, 1.8, 2.0, 0.6, 0.8, 0.8, 0.7, 0.7, 0.9, 1.2, 0.5])
        self.assertTrue(v['demand'][0]['today'])
        self.assertEqual((v['today']['demand'], v['tomorrow']['demand']), (1.0, 1.1))
        self.assertEqual(v['stalls'][0]['forecast'], dict(profit=191100, buyout=90000))   # 13 000 × 14,7
        self.assertEqual(self.view(t=at(5, 12))['stalls'][0]['forecast']['profit'], 13000 * (20 + 6 + 8 + 8 + 7 + 7 + 9 + 12 + 5) // 10)
        self.assertTrue(v['canBuy'] and v['stalls'][0]['canBuy'])
        self.assertEqual((v['buyout'], v['king'], v['kingTitle'], v['garland']), (90000, 50000, 'Ёлочный король', dict(price=40000, pct=30)))
        self.assertEqual(v['buyUntil'], at(12, 0) - 1)

    def test_buy_whole_and_daily_profit(self):
        sid = self.ids[0]
        w, fund, total = self.wallet('1'), self.fund(), self.money()
        self.assertEqual(self.act('1', 'buy', id=sid), 'Базар у Пруда теперь твой')
        self.assertEqual(self.wallet('1'), w - 150000)
        self.assertEqual(self.fund(), fund + 150000)              # the purchase goes to the club fund
        self.assertEqual(self.money(), total)
        self.assertIn('открыл(а) Базар у Пруда за 150 000 ₽', self.posts()[-1])
        with self.assertRaisesRegex(ValueError, 'уже куплен'):
            self.act('2', 'buy', id=sid)
        with self.assertRaisesRegex(ValueError, 'один базар на игрока'):
            self.act('1', 'buy', id=self.ids[1])
        v = self.view()
        st = v['stalls'][0]
        self.assertEqual((st['status'], st['mine'], st['today'], st['toyDaily'], v['mine']), ('live', 100.0, 13000, True, sid))
        self.assertEqual(st['owners'], [dict(id='1', name='User 1', pct=100.0)])
        self.tick(at(0, 23))
        self.assertEqual(self.income('1'), 0)                     # the day is paid after it ends
        self.tick(at(1, 0, 1))
        self.assertEqual(self.income('1'), 13000)                 # the purchase day counts in full
        self.assertEqual(self.snow('1', 'kassa'), 13)             # 1 ❄ per 1 000 ₽ like any kassa
        self.assertEqual(len(self.toys('1', 'bazaar')), 1)        # 100% ≥ 25%: one toy a day
        self.tick(at(1, 12))
        self.assertEqual(self.income('1'), 13000)                 # once
        self.assertEqual(self.view(t=at(1, 12))['stalls'][0]['revenue'], 13000)
        self.assertEqual(self.money(), total + 13000)             # the daily profit is business income

    def test_season_income_by_demand_buyout_and_king(self):
        a, b = self.ids[0], self.ids[1]
        self.act('1', 'buy', id=a)
        self.act('2', 'buy', at(5, 9), id=b)                    # 31 December: ×2,0
        self.tick(at(13, 12))                                    # 8 January noon: paid up to the 7th
        self.assertEqual(self.income('1'), 191100 - 6500)
        self.assertEqual(self.income('2'), 13000 * (20 + 6 + 8 + 8 + 7 + 7 + 9 + 12) // 10)
        w1, w2, fund = self.wallet('1'), self.wallet('2'), self.fund()
        self.tick(season.END + 5)
        self.assertEqual(self.income('1'), 191100)
        self.assertEqual(self.income('2'), 13000 * 82 // 10)
        self.assertEqual(self.wallet('1'), w1 + 6500 + 90000 + 50000)    # last day, buyout, king
        self.assertEqual(self.wallet('2'), w2 + 6500 + 90000)
        self.assertEqual(self.fund(), fund - 90000 * 2 - 50000)        # buyout and bonus come from the fund
        self.assertEqual(bank.first(self.db, "SELECT count(*) FROM season_paid WHERE c=? AND key LIKE 'stall%'", C), 3)
        self.assertEqual({r['status'] for r in self.view(t=season.END + 5)['stalls'] if r['id'] in (a, b)}, {'closed'})
        self.assertTrue(self.view(t=season.END + 5)['stalls'][0]['king'])
        self.assertEqual(bank.first(self.db, "SELECT item FROM season_owned WHERE c=? AND u='1' AND item='king'", C), 'king')
        self.assertEqual(season.state(self.db, C, '1', season.END + 5)['season']['titles'], ['Ёлочный король'])
        post = [x for x in self.posts() if 'Ёлочные базары закрылись' in x][-1]
        self.assertIn('👑 Базар у Пруда · User 1 · прибыль за сезон 191 100 ₽ · +50 000 ₽ и титул «Ёлочный король»', post)
        self.tick(season.END + 60)                                # once
        self.assertEqual(self.wallet('1'), w1 + 6500 + 90000 + 50000)
        self.assertEqual(len(self.toys('1', 'bazaar')), 14)

    def test_garland_and_boosts(self):
        sid = self.ids[2]
        self.act('3', 'buy', id=sid)
        fund = self.fund()
        self.tick(at(1, 0, 1))
        self.assertEqual(self.act('3', 'garland', at(1, 10), id=sid), '«Гирлянды» висят: +30% выручки')
        self.assertEqual(self.fund(), fund + 40000)               # full price, no season sale
        with self.assertRaisesRegex(ValueError, 'уже висят'):
            self.act('3', 'garland', at(1, 11), id=sid)
        self.tick(at(2, 0, 1))
        self.assertEqual(self.income('3'), 13000 + 13000 * 11 // 10 * 130 // 100)
        # A firm boost from the shop works on a stall too (the id of a stall is negative for boosts).
        self.db.execute("INSERT INTO season_boost(c,u,pct,days,scope,src,t,key) VALUES(?,?,?,?,?,?,?,?)", (C, '3', 25, 3, 'firm', 'shop', at(2, 9), 'b1'))
        bid = bank.first(self.db, "SELECT id FROM season_boost WHERE key='b1'")
        self.act('1', 'buy', at(2, 9), id=self.ids[0])
        with self.assertRaisesRegex(ValueError, 'есть доля'):
            season.activate(self.db, C, '3', at(2, 10), bid, -self.ids[0])
        season.activate(self.db, C, '3', at(2, 10), bid, -sid)
        self.assertEqual(self.view('3', at(2, 11))['stalls'][2]['boost'], 25)
        self.assertEqual(season.boosts(self.db, C, '3', at(2, 11))[0]['firm'], 'Базар в Парке')
        self.tick(at(3, 0, 1))
        day2 = 13000 * 12 // 10 * 130 // 100 * 125 // 100
        self.assertEqual(self.income('3'), 13000 + 13000 * 11 // 10 * 130 // 100 + day2)

    def test_garland_does_not_reach_back(self):
        sid = self.ids[0]
        self.act('1', 'buy', id=sid)
        self.act('1', 'garland', at(1, 0, 0), id=sid)            # before the scheduler paid the 26th
        self.tick(at(1, 0, 1))
        self.assertEqual(self.income('1'), 13000)

    def test_deadline(self):
        with self.assertRaisesRegex(ValueError, 'до 6 января 23:59'):
            self.act('1', 'buy', at(12, 0), id=self.ids[0])
        self.assertFalse(self.view(t=at(12, 0))['stalls'][0]['canBuy'])
        self.act('1', 'buy', at(12, 0) - 1, id=self.ids[0])
        self.tick(at(14, 1))
        self.assertEqual(self.income('1'), 13000 * (9 + 12 + 5) // 10)


class Pools(Bazaar):
    def test_pool_shares_by_pledges_and_toys_from_25_percent(self):
        sid = self.ids[1]
        w = {u: self.wallet(u) for u in '123'}
        total, fund = self.money(), self.fund()
        self.assertEqual(self.act('1', 'pool', id=sid, n=50000), 'Взнос 50 000 ₽ принят. Осталось собрать 100 000 ₽')
        self.assertIn('собирает складчину на Базар на Площади', self.posts()[-1])
        v = self.view('2')['stalls'][1]
        self.assertEqual((v['status'], v['pool']['left'], v['pool']['ends']), ('pool', 100000, self.now + 86400))
        with self.assertRaisesRegex(ValueError, 'складчина'):
            self.act('2', 'buy', id=sid)
        with self.assertRaisesRegex(ValueError, 'один базар'):
            self.act('1', 'buy', id=self.ids[0])                 # a pledge holds the player's one stall
        pid = v['pool']['id']
        self.act('2', 'pledge', pool=pid, n=60000)
        self.assertEqual(self.fund(), fund)                      # pledges wait, the fund gets the full price at once
        self.assertEqual(bazaar.capital(self.db, C, '2'), 60000)
        self.assertEqual(self.act('3', 'pledge', pool=pid, n=90000), 'Базар на Площади куплен складчиной')   # capped at what is left
        self.assertEqual(self.wallet('3'), w['3'] - 40000)
        self.assertEqual(self.shares(sid), {'2': 4001, '1': 3333, '3': 2666})
        self.assertEqual(self.fund(), fund + 150000)
        self.assertEqual(self.money(), total)
        self.assertEqual(bazaar.capital(self.db, C, '2'), 90000 * 4001 // 10000)
        self.assertGreaterEqual(business.capital(self.db, C, '2')[0], 90000 * 4001 // 10000)
        self.tick(at(1, 0, 1))
        parts = {u: self.income(u) for u in '123'}
        self.assertEqual(sum(parts.values()), 13000)
        self.assertEqual(parts, {'2': 13000 - 13000 * 3333 // 10000 - 13000 * 2666 // 10000, '1': 13000 * 3333 // 10000, '3': 13000 * 2666 // 10000})
        self.assertEqual([len(self.toys(u, 'bazaar')) for u in '123'], [1, 1, 1])

    def test_small_share_gets_no_toy(self):
        sid = self.ids[0]
        self.act('1', 'pool', id=sid, n=120000)
        self.act('2', 'pledge', pool=self.view()['stalls'][0]['pool']['id'], n=30000)
        self.assertEqual(self.shares(sid), {'1': 8000, '2': 2000})
        self.tick(at(1, 0, 1))
        self.assertEqual((len(self.toys('1', 'bazaar')), len(self.toys('2', 'bazaar'))), (1, 0))

    def test_pool_expires_after_24_hours(self):
        sid = self.ids[0]
        w1, w2 = self.wallet('1'), self.wallet('2')
        self.act('1', 'pool', id=sid, n=50000)
        pid = self.view()['stalls'][0]['pool']['id']
        self.act('2', 'pledge', pool=pid, n=20000)
        self.assertEqual(self.act('2', 'unpledge', pool=pid), 'Взнос возвращён')
        self.act('2', 'pledge', pool=pid, n=20000)
        with self.assertRaisesRegex(ValueError, 'Взнос от'):
            self.act('3', 'pledge', pool=pid, n=5000)
        self.tick(self.now + 86400 - 1)
        self.assertEqual(self.view()['stalls'][0]['status'], 'pool')
        with self.assertRaisesRegex(ValueError, 'закончился'):
            self.act('3', 'pledge', self.now + 86400, pool=pid, n=80000)
        self.tick(self.now + 86400)
        self.assertEqual((self.wallet('1'), self.wallet('2')), (w1, w2))
        self.assertEqual(self.view(t=self.now + 86400)['stalls'][0]['status'], 'free')
        self.act('3', 'buy', self.now + 86401, id=sid)

    def test_pools_end_with_the_sales(self):
        w1 = self.wallet('1')
        self.act('1', 'pool', at(11, 23), id=self.ids[0], n=50000)
        self.tick(at(12, 0) + 30)
        self.assertEqual(self.wallet('1'), w1)

    def test_one_stall_per_holding(self):
        h = self.db.execute("INSERT INTO joint38(c,name,badge) VALUES(?,?,?)", (C, 'Дом', 'x')).lastrowid
        for u in '12':
            self.db.execute('INSERT INTO joint_member38(h,u) VALUES(?,?)', (h, u))
        self.act('1', 'buy', id=self.ids[0])
        with self.assertRaisesRegex(ValueError, 'В твоём холдинге уже есть другой базар'):
            self.act('2', 'buy', id=self.ids[1])
        with self.assertRaisesRegex(ValueError, 'В твоём холдинге'):
            self.act('2', 'pool', id=self.ids[1], n=50000)
        self.assertIn('холдинге', self.view('2')['stalls'][1]['why'])
        self.act('3', 'buy', id=self.ids[1])


class Owners(Bazaar):
    def test_early_sale_to_the_club(self):
        sid = self.ids[0]
        self.act('1', 'buy', id=sid)
        self.act('1', 'garland', id=sid)
        w, fund = self.wallet('1'), self.fund()
        self.assertEqual(self.act('1', 'sell', at(2, 12), id=sid), 'Базар у Пруда продан клубу за 90 000 ₽')
        self.assertEqual(self.wallet('1'), w + 90000 + 13000 * 130 // 100 + 13000 * 11 // 10 * 130 // 100)   # the finished days first
        self.assertEqual(self.fund(), fund - 90000)
        st = self.view(t=at(2, 12))['stalls'][0]
        self.assertEqual((st['status'], st['owners'], st['garland'], st['revenue']), ('free', [], False, 0))
        self.tick(at(3, 0, 1))
        self.assertEqual(self.income('1'), 13000 * 130 // 100 + 13000 * 11 // 10 * 130 // 100)   # the day of the sale is not paid
        self.act('1', 'buy', at(3, 1), id=self.ids[1])          # free to take another stall

    def test_co_owners_agree_to_sell_and_to_garlands(self):
        sid = self.ids[0]
        self.act('1', 'pool', id=sid, n=100000)
        self.act('2', 'pledge', pool=self.view()['stalls'][0]['pool']['id'], n=50000)
        self.assertIn('Нужно согласие всех', self.act('1', 'garland', id=sid))
        self.assertFalse(self.view()['stalls'][0]['garland'])
        self.assertEqual(self.view()['stalls'][0]['votes'], {'garland': ['1']})
        w1, w2 = self.wallet('1'), self.wallet('2')
        self.act('2', 'garland', id=sid)
        self.assertEqual((self.wallet('1'), self.wallet('2')), (w1 - 26668, w2 - 13332))   # by shares, the biggest holder rounds
        self.assertIn('Нужно согласие всех', self.act('2', 'sell', id=sid))
        with self.assertRaisesRegex(ValueError, 'не твой'):
            self.act('3', 'sell', id=sid)
        w1, w2 = self.wallet('1'), self.wallet('2')
        self.act('1', 'sell', self.now + 60, id=sid)
        self.assertEqual((self.wallet('1') - w1, self.wallet('2') - w2), (60003, 29997))

    def test_share_sale_to_a_player(self):
        sid = self.ids[0]
        self.act('1', 'buy', id=sid)
        self.act('2', 'buy', id=self.ids[1])
        with self.assertRaisesRegex(ValueError, 'до 100%'):
            self.act('1', 'offer', id=sid, to='3', pct=101, price=1)
        self.assertIn('Предложение отправлено', self.act('1', 'offer', id=sid, to='3', pct=30, price=50000))
        offers = self.view('3')['offers']
        self.assertEqual((offers[0]['pct'], offers[0]['price'], offers[0]['out']), (30.0, 50000, False))
        with self.assertRaisesRegex(ValueError, 'Ждём ответа покупателя'):
            self.act('1', 'accept', offer=offers[0]['id'])
        w1, w3 = self.wallet('1'), self.wallet('3')
        self.assertEqual(self.act('3', 'accept', at(1, 10), offer=offers[0]['id']), 'Доля 30% теперь твоя')
        self.assertEqual(self.shares(sid), {'1': 7000, '3': 3000})
        self.assertEqual(self.wallet('3'), w3 - 50000)
        self.assertEqual(self.wallet('1'), w1 + 50000 + 13000)   # the 26th belonged to the seller alone
        self.assertEqual(self.income('3'), 0)
        self.act('1', 'offer', at(1, 11), id=sid, to='2', pct=10, price=0)
        with self.assertRaisesRegex(ValueError, 'один базар на игрока'):
            self.act('2', 'accept', at(1, 12), offer=self.view('2', at(1, 12))['offers'][0]['id'])
        self.tick(at(2, 0, 1))
        self.assertEqual(self.income('3'), 13000 * 11 // 10 * 3000 // 10000)
        self.assertEqual(len(self.toys('3', 'bazaar')), 1)       # 30% ≥ 25%


if __name__ == '__main__':
    unittest.main()
