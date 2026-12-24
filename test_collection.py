"""Коллекция игрушек (Новогодний сезон, волна 2): workshop, half set, full set, trading; season tasks of wave 2."""
from unittest.mock import patch
import unittest

import bank
import season
from test_season import Base, C, at


class Shelf(Base):
    def setUp(self):
        super().setUp()
        self.now = at(1, 12)
        self.n = 0

    def give(self, u, *kinds):
        for k in kinds:
            self.n += 1
            season.give_toy(self.db, C, u, self.now, 'test', f'test:{self.n}', toy=k)

    def count(self, u, kind):
        return bank.first(self.db, 'SELECT count(*) FROM season_toy WHERE c=? AND u=? AND toy=?', C, u, kind)

    def act(self, u, do, t=None, **kw):
        return season.api(self.db, C, u, dict(act='collection', do=do, **kw), self.now if t is None else t)

    def view(self, u='1', t=None):
        return season.collection(self.db, C, u, self.now if t is None else t)


class Workshop(Shelf):
    def test_view(self):
        self.give('1', 'ball', 'ball', 'cone', 'star')
        v = self.view()
        self.assertEqual((v['have'], v['total'], v['dupes']), (3, 10, 1))
        self.assertEqual(len(v['missing']), 7)
        ball = next(k for k in v['kinds'] if k['toy'] == 'ball')
        self.assertEqual((ball['name'], ball['rarity'], ball['count'], ball['spare'], ball['reserved']), ('Шар', 'common', 2, 1, 0))
        self.assertEqual(v['workshop']['common'], dict(spare=1, need=3, gives='rare', can=False))
        self.assertEqual(v['half'], dict(snow=300, can=False, claimed=False))
        self.assertEqual((v['set']['rub'], v['set']['first'], v['set']['title'], v['set']['until'], v['set']['can']),
                         (50000, 25000, 'Хранитель ёлки', season.END, False))
        self.assertEqual([s['src'] for s in v['sources']], ['calendar', 'tasks', 'tree', 'win', 'bazaar', 'chest'])
        hub = season.api(self.db, C, '1', dict(act='view'), self.now)['season']
        self.assertEqual(hub['collection']['have'], 3)
        self.assertEqual(len(hub['bazaar']['stalls']), 3)
        self.assertEqual(hub['titles'], [])

    def test_three_duplicates_make_a_higher_rarity(self):
        self.give('1', 'ball', 'ball', 'ball', 'ball', 'cone')
        with patch('secrets.randbelow', return_value=2):
            out = self.act('1', 'workshop', rarity='common')
        self.assertEqual(out['receipt'], 'Мастерская: «Куранты»')
        self.assertEqual((self.count('1', 'ball'), self.count('1', 'cone'), self.count('1', 'chimes')), (1, 1, 1))
        with self.assertRaisesRegex(ValueError, 'Не хватает повторов|Нужно 3 повтора'):
            self.act('1', 'workshop', rarity='common')
        # Mixed duplicates of one rarity, picked by the player.
        self.give('1', 'cone', 'bell', 'bell', 'snowman', 'snowman')
        with self.assertRaisesRegex(ValueError, 'Не хватает повторов: Шишка'):
            self.act('1', 'workshop', pick=['cone', 'cone', 'bell'])
        with self.assertRaisesRegex(ValueError, 'одной редкости'):
            self.act('1', 'workshop', pick=['cone', 'bell', 'chimes'])
        with patch('secrets.randbelow', return_value=0):
            self.act('1', 'workshop', pick=['cone', 'bell', 'snowman'])
        self.assertEqual([self.count('1', k) for k in ('cone', 'bell', 'snowman', 'nutcracker')], [1, 1, 1, 1])
        # Rare to legendary; legendary is the top.
        self.give('1', 'chimes', 'chimes', 'nutcracker')
        with patch('secrets.randbelow', return_value=1):
            self.assertEqual(self.act('1', 'workshop', rarity='rare')['receipt'], 'Мастерская: «Звезда»')
        with self.assertRaisesRegex(ValueError, 'Из легендарных'):
            self.act('1', 'workshop', rarity='legendary')
        log = [x for x, in self.db.execute("SELECT act FROM season_toylog WHERE c=? AND u='1'", (C,))]
        self.assertEqual(log, ['workshop'] * 3)
        with self.assertRaisesRegex(ValueError, 'закрыта'):
            season.workshop(self.db, C, '1', season.END + 1)

    def test_half_set(self):
        self.give('2', 'ball', 'icicle', 'cone', 'bell')
        with self.assertRaisesRegex(ValueError, 'все 5 обычных'):
            self.act('2', 'half')
        self.give('2', 'snowman')
        self.assertTrue(self.view('2')['half']['can'])
        self.assertEqual(self.act('2', 'half')['receipt'], 'Коллекция · +300 ❄')
        self.assertEqual(self.snow('2', 'collection'), 300)
        self.assertEqual(self.view('2')['have'], 5)              # the toys stay on the shelf
        with self.assertRaisesRegex(ValueError, 'уже получена'):
            self.act('2', 'half')
        self.assertTrue(self.view('2')['half']['claimed'])

    def test_full_set_and_the_first_collector(self):
        everything = list(season.TOYS)
        self.give('1', *everything[:-1])
        with self.assertRaisesRegex(ValueError, 'Собери все 10'):
            self.act('1', 'set')
        self.give('1', everything[-1])
        self.give('2', *everything)
        total, fund, w1, w2 = self.money(), self.fund(), self.wallet('1'), self.wallet('2')
        out = self.act('1', 'set')
        self.assertEqual(out['receipt'], 'Титул «Хранитель ёлки» · +75 000 ₽ · первый в клубе!')
        self.assertEqual(self.wallet('1'), w1 + 75000)
        self.assertIn('User 1 первым в клубе собрал(а) все 10 игрушек', self.posts()[-1])
        self.assertEqual(out['season']['titles'], ['Хранитель ёлки'])
        v = self.view('2')
        self.assertEqual((v['set']['firstTaken'], v['set']['firstName'], v['set']['firstMe'], v['set']['can']), (True, 'User 1', False, True))
        self.assertEqual(self.act('2', 'set')['receipt'], 'Титул «Хранитель ёлки» · +50 000 ₽')
        self.assertEqual(self.wallet('2'), w2 + 50000)
        self.assertEqual(self.fund(), fund - 125000)            # every ruble from the fund
        self.assertEqual(self.money(), total)
        with self.assertRaisesRegex(ValueError, 'уже получена'):
            self.act('1', 'set')
        self.give('3', *everything)
        with self.assertRaisesRegex(ValueError, 'до 8 января 23:59'):
            season.full_set(self.db, C, '3', season.END + 1)
        self.assertEqual(season.first_collector(self.db, C), '1')


class Trading(Shelf):
    def test_sale_for_rubles_with_two_percent_to_the_fund(self):
        self.give('1', 'frost', 'ball')
        total, fund, w1, w2 = self.money(), self.fund(), self.wallet('1'), self.wallet('2')
        out = self.act('1', 'sell', item='frost', price=40000)
        self.assertEqual(out['receipt'], '«Дед Мороз» выставлена за 40 000 ₽')
        tid = out['season']['collection']['trades']['mine'][0]['id']
        market = self.view('2')['trades']['market']
        self.assertEqual([(x['item'], x['price'], x['fee'], x['canAccept']) for x in market], [('frost', 40000, 800, True)])
        self.assertEqual(self.view('1')['kinds'][8]['reserved'], 1)
        with self.assertRaisesRegex(ValueError, 'уже в другом предложении'):
            self.act('1', 'sell', item='frost', price=500)
        with self.assertRaisesRegex(ValueError, 'Это твоё'):
            self.act('1', 'accept', id=tid)
        self.assertEqual(self.act('2', 'accept', id=tid)['receipt'], '«Дед Мороз» теперь твоя за 40 000 ₽')
        self.assertEqual((self.count('1', 'frost'), self.count('2', 'frost')), (0, 1))
        self.assertEqual(self.wallet('2'), w2 - 40000)
        self.assertEqual(self.wallet('1'), w1 + 39200)
        self.assertEqual(self.fund(), fund + 800)
        self.assertEqual(self.money(), total)
        with self.assertRaisesRegex(ValueError, 'закрыто'):
            self.act('3', 'accept', id=tid)
        # The bought toy is the buyer's like any other: it can go on sale again and into the workshop.
        self.act('2', 'sell', item='frost', price=100)

    def test_limits_cancel_decline_and_targets(self):
        self.give('1', 'ball', 'cone', 'bell')
        for price in (99, 1_000_001, '500'):
            with self.assertRaisesRegex(ValueError, 'Цена от'):
                self.act('1', 'sell', item='ball', price=price)
        with self.assertRaisesRegex(ValueError, 'нет на полке'):
            self.act('1', 'sell', item='star', price=500)
        to3 = self.act('1', 'sell', item='ball', price=500, to='3')['season']['collection']['trades']['mine'][0]['id']
        self.assertEqual(self.view('2')['trades']['market'], [])
        with self.assertRaisesRegex(ValueError, 'другому игроку'):
            self.act('2', 'accept', id=to3)
        self.assertEqual(self.view('3')['trades']['senders'], ['User 1'])
        self.assertEqual(self.act('3', 'decline', id=to3)['receipt'], 'Ты отказался(ась)')
        tid = self.act('1', 'sell', item='cone', price=500)['season']['collection']['trades']['mine'][0]['id']
        with self.assertRaisesRegex(ValueError, 'не твоё'):
            self.act('2', 'cancel', id=tid)
        self.assertEqual(self.act('1', 'cancel', id=tid)['receipt'], 'Предложение снято')
        self.assertEqual(self.view('1')['kinds'][2]['reserved'], 0)
        tid = self.act('1', 'sell', item='bell', price=500_000)['season']['collection']['trades']['mine'][0]['id']
        self.db.execute("UPDATE b11_user SET safe=1000 WHERE c=? AND u='4'", (C,))
        with self.assertRaisesRegex(ValueError, 'не хватает'):
            self.act('4', 'accept', id=tid)
        with self.assertRaisesRegex(ValueError, 'Обмен закрыт'):
            season.trade_answer(self.db, C, '2', season.END + 1, tid, True)

    def test_reserved_copies_stay_out_of_the_workshop(self):
        self.give('1', 'ball', 'ball', 'ball', 'ball')
        self.act('1', 'sell', item='ball', price=500)
        self.assertEqual(self.view('1')['workshop']['common']['spare'], 2)
        with self.assertRaisesRegex(ValueError, 'Не хватает|Нужно 3'):
            self.act('1', 'workshop')

    def test_swap_one_for_one(self):
        self.give('1', 'ball')
        self.give('2', 'icicle')
        with self.assertRaisesRegex(ValueError, 'конкретному игроку'):
            self.act('1', 'swap', item='ball', want='icicle')
        with self.assertRaisesRegex(ValueError, 'взамен'):
            self.act('1', 'swap', item='ball', want='ball', to='2')
        out = self.act('1', 'swap', item='ball', want='cone', to='2')
        tid = out['season']['collection']['trades']['mine'][0]['id']
        incoming = self.view('2')['trades']['incoming']
        self.assertEqual([(x['item'], x['want'], x['canAccept'], x['price']) for x in incoming], [('ball', 'cone', False, 0)])
        with self.assertRaisesRegex(ValueError, 'свободная «Шишка»'):
            self.act('2', 'accept', id=tid)
        self.act('1', 'cancel', id=tid)
        total = self.money()
        tid = self.act('1', 'swap', item='ball', want='icicle', to='2')['season']['collection']['trades']['mine'][0]['id']
        self.assertEqual(self.act('2', 'accept', id=tid)['receipt'], 'Обмен состоялся: «Шар» за «Сосулька»')
        self.assertEqual([self.count('1', 'ball'), self.count('1', 'icicle'), self.count('2', 'ball'), self.count('2', 'icicle')], [0, 1, 1, 0])
        self.assertEqual(self.money(), total)                    # a swap moves no money


class Tasks(Base):
    """The tasks wave 1 left out: «Сыграй в Мешок», «Выиграй Снежную дуэль», «Выиграй Мешок со ставкой от 2 500 ₽»."""

    def task(self, u, tier, code, t):
        d = season.day(t)
        self.db.execute('INSERT INTO season_task(c,u,d,slot,tier,code,target,base,t) VALUES(?,?,?,?,?,?,?,?,?)',
                        (C, u, d, season.TIERS.index(tier), tier, code, season.TASKS[tier][code][2], season.last_event(self.db), t))

    def done(self, u, code, t):
        return bank.first(self.db, 'SELECT done FROM season_task WHERE c=? AND u=? AND d=? AND code=?', C, u, season.day(t), code)

    def test_bag_and_duel_tasks(self):
        t = at(1, 15)
        for u in '123':
            self.task(u, 'easy', 'bag1', t)
        self.task('1', 'hard', 'bag2500', t)
        self.task('2', 'hard', 'bag2500', t)
        self.task('1', 'medium', 'duelwin', t)
        season.match(self.db, C, 'uno', 1, list('123'), ['1'], t)
        self.assertEqual([self.done(u, 'bag1', t) for u in '123'], [0, 0, 0])    # another game does not count
        season.match(self.db, C, 'bag', 2, list('123'), ['2'], t)
        season.won(self.db, C, 'bag', 2, ['2'], 1000, t)
        self.assertEqual([self.done(u, 'bag1', t) for u in '123'], [1, 1, 1])
        self.assertEqual(self.done('2', 'bag2500', t), 0)       # the stake was below 2 500 ₽
        season.match(self.db, C, 'bag', 3, list('123'), ['1'], t)
        season.won(self.db, C, 'bag', 3, ['1'], 2500, t)
        self.assertEqual(self.done('1', 'bag2500', t), 1)
        self.assertEqual(self.done('1', 'duelwin', t), 0)
        season.match(self.db, C, 'duel', 4, ['1', '3'], ['1'], t)
        self.assertEqual(self.done('1', 'duelwin', t), 1)
        self.assertGreater(self.snow('1', 'task'), 0)

    def test_tasks_are_in_the_daily_pool(self):
        self.assertIn('bag1', season.options(self.db, C, '1', at(1, 12), 'easy'))
        self.assertIn('duelwin', season.options(self.db, C, '1', at(1, 12), 'medium'))
        self.assertIn('bag2500', season.options(self.db, C, '1', at(1, 12), 'hard'))


if __name__ == '__main__':
    unittest.main()
