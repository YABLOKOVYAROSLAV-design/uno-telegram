"""Снежная дуэль (Новогодний сезон, волна 2). Run with python -m unittest test_duel."""
from contextlib import closing
from unittest.mock import patch
import json
import unittest

import bank
import club
import duel
import season
import server
import tourney
from test_season import Base, C, at

HIT_A = ((0, 2, False), (1, 0, False))       # a throws left into b's dodge left, b throws centre past a (right)
MISS = ((0, 0, False), (1, 1, False))        # both throw where the other did not go
BOTH = ((0, 1, False), (1, 0, False))        # both hit


class Fixed:
    """A stand-in for game.rng: every random lane is the same."""
    def __init__(self, lane):
        self.lane = lane

    def randrange(self, n):
        return self.lane


class Duels(Base):
    def setUp(self):
        super().setUp()
        self.now = at(0, 15)

    def api(self, u, act='view', t=None, **kw):
        return duel.api(self.db, C, u, dict(act=act, **kw), self.now if t is None else t)

    def challenge(self, a='1', b='2', stake=5000, t=None, **kw):
        out = self.api(a, 'challenge', t, stake=stake, to=b, **kw)
        return out['mine'][0]['id']

    def state(self, did, u='1', t=None):
        return self.api(u, 'view', t, id=did)['duel']

    def play(self, did, rounds, a='1', b='2', t=None):
        """Both open the duel, then each round both pick at its start. rounds: [((throw, dodge, ice) of a, (...) of b)]."""
        t = self.now if t is None else t
        self.api(a, 'ready', t, id=did)
        self.api(b, 'ready', t, id=did)
        for pa, pb in rounds:
            st = self.state(did, a, t)
            if st['status'] != 'live':
                break
            t = max(t, st['start'])
            for u, (throw, dodge, ice) in ((a, pa), (b, pb)):
                self.api(u, 'pick', t, id=did, round=st['round'], throw=throw, dodge=dodge, ice=ice)
        return self.state(did, a, t)

    def duel_posts(self):
        return [x for x in self.posts() if x.startswith('❄') or x.startswith('[DUEL:')]

    def escrow(self, u):
        return bank.ingame(self.db, C, u)['tables']


class Rules(Duels):
    def test_accusative(self):
        self.assertEqual([duel.accusative(n) for n in ('Влад', 'Игорь', 'Маша', 'Ваня', 'Никита', 'User 2', 'vlad')],
                         ['Влада', 'Игоря', 'Машу', 'Ваню', 'Никиту', 'User 2', 'vlad'])

    def test_escrow_hits_ice_and_payout(self):
        total, fund = self.money(), self.fund()
        w1, w2 = self.wallet('1'), self.wallet('2')
        did = self.challenge(stake=5000)
        self.assertEqual(self.wallet('1'), w1 - 5000)          # the stake waits in escrow
        self.assertEqual(self.escrow('1'), 5000)
        self.assertEqual(self.money() + 5000, total)
        incoming = self.api('2')['incoming']
        self.assertEqual([x['id'] for x in incoming], [did])
        self.assertEqual(incoming[0]['ops'], {'accept': 'Принять', 'decline': 'Отказаться'})
        self.assertEqual((incoming[0]['pot'], incoming[0]['prize'], incoming[0]['expires']), (10000, 9800, self.now + 600))
        self.api('2', 'accept', id=did)
        self.assertEqual(self.wallet('2'), w2 - 5000)
        self.assertEqual(self.escrow('2'), 5000)
        st = self.state(did)
        self.assertEqual((st['status'], st['ops']), ('ready', {'ready': 'Я готов'}))
        with self.assertRaisesRegex(ValueError, 'не началась'):
            self.api('1', 'pick', id=did, round=1, throw=0, dodge=0)
        self.api('1', 'ready', id=did)
        st = self.api('2', 'ready', id=did)['duel']
        self.assertEqual((st['status'], st['round'], st['start'], st['deadline']), ('live', 1, self.now + 3, self.now + 11))
        self.assertEqual((st['countdown'], st['left']), (3, 11))
        t = st['start']
        self.api('1', 'pick', t, id=did, round=1, throw=0, dodge=2)
        st = self.state(did, '2', t)
        self.assertEqual(st['picked'], {'1': True, '2': False})                # «выбрал», but not what
        self.assertIsNone(st['myPick'])
        self.assertEqual(st['history'], [])                                    # the opponent's lanes stay hidden
        self.assertNotIn('"dodge"', json.dumps(st))
        self.api('2', 'pick', t, id=did, round=1, throw=1, dodge=0)
        st = self.state(did, '1', t)
        self.assertEqual((st['round'], st['score'], st['myScore'], st['oppScore']), (2, {'1': 1, '2': 0}, 1, 0))
        self.assertEqual(st['history'][0]['hits'], {'1': 1, '2': 0})
        self.assertEqual(st['start'], t + 3)                                   # three seconds to show the throw
        with self.assertRaisesRegex(ValueError, 'Раунд'):
            self.api('1', 'pick', t + 3, id=did, round=1, throw=0, dodge=0)
        t += 3
        self.api('1', 'pick', t, id=did, round=2, throw=2, dodge=0, ice=True)    # ледышка hits: +2
        with self.assertRaisesRegex(ValueError, 'уже сделан'):
            self.api('1', 'pick', t, id=did, round=2, throw=2, dodge=0)
        self.api('2', 'pick', t, id=did, round=2, throw=0, dodge=2)              # 2 hits back
        st = self.state(did, '1', t)
        self.assertEqual((st['score'], st['myIce'], st['oppIce']), ({'1': 3, '2': 1}, True, False))
        self.assertEqual(st['ice'], {'1': {'used': True}, '2': {'used': False}})
        t += 3
        with self.assertRaisesRegex(ValueError, 'Ледышка уже брошена'):
            self.api('1', 'pick', t, id=did, round=3, throw=0, dodge=0, ice=True)
        self.api('1', 'pick', t, id=did, round=3, throw=0, dodge=0)
        self.api('2', 'pick', t, id=did, round=3, throw=2, dodge=1)
        st = self.state(did, '1', t)
        self.assertEqual((st['status'], st['winner'], st['score'], st['pay']), ('done', '1', {'1': 3, '2': 1}, {'1': 9800, '2': 0}))
        self.assertEqual(self.wallet('1'), w1 - 5000 + 9800)
        self.assertEqual(self.wallet('2'), w2 - 5000)
        self.assertEqual(self.fund(), fund + 200)
        self.assertEqual(self.money(), total)
        self.assertEqual((self.escrow('1'), self.escrow('2')), (0, 0))
        self.assertEqual(self.duel_posts()[-1], '❄ User 1 попал(а) ледышкой и выиграл(а) снежную дуэль у User 2 3:1, +9 800 ₽')
        self.assertEqual([x['id'] for x in self.api('2')['recent']], [did])

    def test_sudden_death_then_split(self):
        did = self.challenge(stake=2500)
        self.api('2', 'accept', id=did)
        st = self.play(did, [MISS, MISS, MISS, MISS])
        self.assertEqual((st['status'], st['round'], st['sudden'], st['of']), ('live', 5, True, 5))
        st = self.play(did, [HIT_A])
        self.assertEqual((st['status'], st['winner'], st['score']), ('done', '1', {'1': 1, '2': 0}))
        self.assertTrue(st['history'][-1]['sudden'])

        total, fund = self.money(), self.fund()
        w1, w2 = self.wallet('1'), self.wallet('2')
        did = self.challenge(stake=2500, t=self.now + 100)
        self.api('2', 'accept', self.now + 100, id=did)
        st = self.play(did, [BOTH, MISS, BOTH, MISS, BOTH], t=self.now + 100)
        self.assertEqual((st['status'], st['winner'], st['score'], st['pay']), ('done', None, {'1': 3, '2': 3}, {'1': 2500, '2': 2500}))
        self.assertEqual(len(st['history']), 5)
        self.assertEqual((self.wallet('1'), self.wallet('2'), self.fund(), self.money()), (w1, w2, fund, total))   # no rake on a split
        self.assertEqual(self.duel_posts()[-1], '❄ Снежная дуэль User 1 и User 2: ничья 3:3, банк поделили')

    def test_timeouts_pick_random_lanes_and_nothing_stalls(self):
        did = self.challenge(stake=1000)
        self.api('2', 'accept', id=did)
        # Nobody opens the duel and nobody picks: it starts 60 s after the accept and every lane is random.
        with patch.object(duel, 'rng', Fixed(0)):              # everyone throws left and dodges left: both hit
            self.db.commit()
            st = self.state(did, '3', self.now + 60 + 3 + 5 * 11)
        self.assertEqual((st['status'], st['winner'], st['score']), ('done', None, {'1': 5, '2': 5}))
        self.assertTrue(all(r['picks'][q]['auto'] for r in st['history'] for q in '12'))
        self.assertEqual(st['history'][0]['at'], self.now + 60 + 3 + 8)
        self.assertIsNone(st['me'])                             # an onlooker sees the duel without picks
        # One player picks, the other runs out of time: the round resolves at the deadline with a random lane.
        did = self.challenge(stake=1000, t=self.now + 200)
        self.api('2', 'accept', self.now + 200, id=did)
        self.api('1', 'ready', self.now + 200, id=did)
        st = self.api('2', 'ready', self.now + 201, id=did)['duel']
        self.api('1', 'pick', st['start'], id=did, round=1, throw=2, dodge=1)
        with patch.object(duel, 'rng', Fixed(2)):              # 2 dodges right: the throw hits; 2 throws right: misses
            st = self.state(did, '1', st['deadline'])
        self.assertEqual((st['round'], st['score']), (2, {'1': 1, '2': 0}))
        self.assertTrue(st['history'][0]['picks']['2']['auto'])
        self.assertFalse(st['history'][0]['picks']['2']['ice'])
        self.assertFalse(st['history'][0]['picks']['1']['auto'])
        # The scheduler finishes a duel nobody looks at.
        with patch.object(duel, 'rng', Fixed(1)):
            season.tick(self.db, st['deadline'] + 60)
        self.assertEqual(duel.row(self.db, did)['status'], 'done')

    def test_decline_cancel_and_expiry_refund(self):
        total = self.money()
        w1 = self.wallet('1')
        a = self.challenge('1', '2', 5000)
        b = self.challenge('1', '3', 2500)
        with self.assertRaisesRegex(ValueError, 'не больше 2'):
            self.challenge('1', '4', 500)
        self.assertEqual(self.api('1')['limits'], dict(open=2, max=2))
        with self.assertRaisesRegex(ValueError, 'Вызов не тебе'):
            self.api('3', 'decline', id=a)
        out = self.api('2', 'decline', id=a)
        self.assertEqual(out['receipt'], 'Ты отказался(ась) от дуэли')
        self.assertEqual(self.wallet('1'), w1 - 2500)
        with self.assertRaisesRegex(ValueError, 'закрыт'):
            self.api('2', 'accept', id=a)
        self.assertEqual(self.api('1', 'cancel', id=b)['receipt'], 'Вызов отменён, ставка вернулась')
        self.assertEqual(self.wallet('1'), w1)
        c = self.challenge('1', '4', 500)
        self.assertEqual(self.wallet('1'), w1 - 500)
        with self.assertRaisesRegex(ValueError, 'сгорел'):
            self.api('4', 'accept', self.now + 600, id=c)
        self.assertEqual(duel.row(self.db, c)['status'], 'expired')
        self.assertEqual(self.wallet('1'), w1)
        self.assertEqual(self.money(), total)
        self.assertEqual(self.escrow('1'), 0)

    def test_limits(self):
        with self.assertRaisesRegex(ValueError, 'Ставка от'):
            self.challenge(stake=400)
        with self.assertRaisesRegex(ValueError, 'Ставка от'):
            self.challenge(stake=25001)
        with self.assertRaisesRegex(ValueError, 'Себя'):
            self.challenge('1', '1')
        with self.assertRaisesRegex(ValueError, 'не заходил'):
            self.challenge('1', '99')
        self.db.execute("UPDATE b11_user SET safe=3000 WHERE c=? AND u='1'", (C,))
        with self.assertRaisesRegex(ValueError, 'не хватает'):
            self.challenge(stake=5000)
        self.db.execute("UPDATE b11_user SET safe=1000000 WHERE c=? AND u='1'", (C,))
        a = self.challenge('1', '2', 1000)
        self.api('1', 'cancel', id=a)
        with self.assertRaisesRegex(ValueError, 'через 50 с'):
            self.challenge('1', '2', 1000, t=self.now + 10)    # 60 s between two challenges to the same player
        self.challenge('1', '3', 1000, t=self.now + 10)       # another target is fine
        self.challenge('1', '2', 1000, t=self.now + 60)
        # Open challenge: the first who accepts plays; a player in a duel cannot take another.
        o = self.challenge('3', None, 1000)
        self.assertIn(o, [x['id'] for x in self.api('4')['open']])
        self.api('4', 'accept', id=o)
        x = self.challenge('2', '4', 1000)
        with self.assertRaisesRegex(ValueError, 'доиграй'):
            self.api('4', 'accept', id=x)
        with self.assertRaisesRegex(ValueError, 'закрыт'):
            self.api('1', 'accept', id=o)
        with self.assertRaisesRegex(ValueError, 'другому игроку'):
            self.api('3', 'accept', id=x)
        with self.assertRaisesRegex(ValueError, 'твой вызов'):
            self.api('2', 'accept', id=x)

    def test_season_only_from_1000_and_four_a_day_per_pair(self):
        def count(u):
            return bank.first(self.db, "SELECT count(*) FROM season_match WHERE c=? AND g='duel' AND u=? AND counted=1", C, u)
        t = self.now
        did = self.challenge(stake=500, t=t)
        self.api('2', 'accept', t, id=did)
        self.play(did, [HIT_A] * 3, t=t)
        self.assertEqual(count('1'), 0)
        self.assertEqual(self.snow('1', 'game'), 0)
        for i in range(5):
            t += 120
            did = self.challenge(stake=1000, t=t)
            self.api('2', 'accept', t, id=did)
            self.play(did, [HIT_A] * 3, t=t)
            self.assertEqual(duel.row(self.db, did)['winner'], '1')
        self.assertEqual((count('1'), count('2')), (4, 4))
        self.assertEqual(self.snow('1', 'game'), 4 * (season.MATCH_SNOW + season.WIN_SNOW))
        self.assertEqual(self.snow('2', 'game'), 4 * season.MATCH_SNOW)
        self.assertEqual(bank.first(self.db, "SELECT count(*) FROM season_ev WHERE c=? AND u='1' AND metric='win' AND g='duel'", C), 4)
        # Another pair still counts the same day.
        t += 120
        did = self.challenge('1', '3', 1000, t=t)
        self.api('3', 'accept', t, id=did)
        self.play(did, [HIT_A] * 3, a='1', b='3', t=t)
        self.assertEqual(count('1'), 5)

    def test_toy_for_a_counted_win(self):
        did = self.challenge(stake=1000)
        self.api('2', 'accept', id=did)
        with patch('secrets.randbelow', return_value=0):
            self.play(did, [HIT_A] * 3)
        self.assertEqual(len(self.toys('1', 'duel')), 1)
        self.assertEqual(self.toys('2', 'duel'), [])
        did = self.challenge(stake=1000, t=self.now + 100)
        self.api('2', 'accept', self.now + 100, id=did)
        with patch('secrets.randbelow', return_value=15):      # 15% means 0..14
            self.play(did, [HIT_A] * 3, t=self.now + 100)
        self.assertEqual(len(self.toys('1', 'duel')), 1)

    def test_through_the_club_api(self):
        auth = lambda raw: ('room', raw, 'User ' + raw, '')
        self.db.commit()
        with patch('time.time', return_value=self.now):
            out = club.transact(server.connect, auth, dict(auth='1', k='home', op='duel', act='challenge', stake=1000, to='2'))
            self.assertEqual(out['receipt'], 'Вызов отправлен')
            did = out['mine'][0]['id']
            out = club.transact(server.connect, auth, dict(auth='2', k='home', op='duel', act='accept', id=did))
        self.assertEqual(out['duel']['status'], 'ready')
        self.assertEqual(out['rules']['round'], 8)
        self.assertEqual(out['rules']['pairCap'], 4)
        self.assertEqual(out['duel']['oppName'], 'User 1')


class Group(Duels):
    def test_parse(self):
        self.assertEqual(duel.parse('/дуэль 5000'), dict(stake=5000, nick=None, tour=False, bot=None))
        self.assertEqual(duel.parse('/дуэль 5 000 @vlad_k'), dict(stake=5000, nick='vlad_k', tour=False, bot=None))
        self.assertEqual(duel.parse('/duel@P28Bot 5к'), dict(stake=5000, nick=None, tour=False, bot='P28Bot'))
        self.assertEqual(duel.parse('/Дуэль турнир @ivan'), dict(stake=None, nick='ivan', tour=True, bot=None))
        self.assertEqual(duel.parse('/дуэль'), dict(stake=None, nick=None, tour=False, bot=None))
        for text in ('/дуэлька 5000', '/duel5000', 'дуэль 5000', '', None):
            self.assertIsNone(duel.parse(text))

    def message(self, u, text, reply=None, **extra):
        m = {'chat': {'id': C, 'type': 'supergroup'}, 'from': {'id': int(u), 'first_name': 'User ' + u}, 'text': text, 'message_id': 10}
        if reply:
            m['reply_to_message'] = {'from': {'id': int(reply), 'first_name': 'User ' + reply}}
        m.update(extra)
        return m

    def test_reply_nick_open_and_errors(self):
        with patch('time.time', return_value=self.now):
            self.assertEqual(duel.command(self.db, C, self.message('1', '/дуэль 5000', reply='2')), '')
            did = bank.first(self.db, "SELECT max(id) FROM season_duel")
            self.assertEqual(duel.row(self.db, did)['b'], '2')
            self.assertEqual(duel.row(self.db, did)['src'], 'group')
            self.assertEqual(self.posts()[-1], f'[DUEL:{did}]❄ User 1 вызывает User 2 на снежную дуэль · 5 000 ₽\nВызов сгорит через 10 мин')
            self.assertIn('Не знаю @vlad', duel.command(self.db, C, self.message('3', '/дуэль 1000 @vlad')))
            duel.seen(self.db, C, 4, 'Vlad')
            self.assertEqual(duel.command(self.db, C, self.message('3', '/дуэль 1000 @vlad')), '')
            self.assertEqual(duel.row(self.db, bank.first(self.db, 'SELECT max(id) FROM season_duel'))['b'], '4')
            self.assertEqual(duel.command(self.db, C, self.message('2', '/дуэль 2к')), '')
            open_ = duel.row(self.db, bank.first(self.db, 'SELECT max(id) FROM season_duel'))
            self.assertEqual((open_['b'], open_['stake']), (None, 2000))
            self.assertIn('вызывает всех', self.posts()[-1])
            mention = self.message('4', '/дуэль 1000 Игорь', entities=[{'type': 'text_mention', 'offset': 13, 'length': 5, 'user': {'id': 1}}])
            self.assertEqual(duel.command(self.db, C, mention), '')
            self.assertEqual(duel.row(self.db, bank.first(self.db, 'SELECT max(id) FROM season_duel'))['b'], '1')
            self.assertIn('Напиши ставку', duel.command(self.db, C, self.message('1', '/дуэль', reply='3')))
            self.assertIn('Ставка от', duel.command(self.db, C, self.message('1', '/дуэль 100', reply='3')))
            self.assertIn('Сначала открой клуб', duel.command(self.db, C, self.message('77', '/дуэль 1000', reply='3')))
            self.assertIsNone(duel.command(self.db, C, self.message('1', 'привет')))

    def test_callback_declines_and_refunds(self):
        w1 = self.wallet('1')
        did = self.challenge('1', '2', 5000)
        with patch('time.time', return_value=self.now + 5):
            self.assertEqual(duel.callback(self.db, C, '3', f'duel:no:{did}'), 'Вызов не тебе')
            self.assertEqual(duel.callback(self.db, C, '2', f'duel:no:{did}'), 'Ты отказался(ась) от дуэли')
            self.assertEqual(duel.callback(self.db, C, '2', f'duel:no:{did}'), 'Вызов уже закрыт')
            self.assertEqual(duel.callback(self.db, C, '2', 'duel:no:x'), 'Кнопка устарела')
        self.assertEqual(self.wallet('1'), w1)
        o = self.challenge('1', None, 1000, t=self.now + 10)
        with patch('time.time', return_value=self.now + 11):
            self.assertEqual(duel.callback(self.db, C, '1', f'duel:no:{o}'), 'Вызов отменён, ставка вернулась')

    def test_group_post_keyboard_and_edit(self):
        sent = []

        def telegram(method, data):
            sent.append((method, data))
            return {'message_id': 77}
        did = self.challenge('1', '2', 5000)
        text = [x for x in self.posts() if x.startswith(f'[DUEL:{did}]')][-1]
        with patch.object(server, 'telegram', telegram):
            server.report10(self.db, 'P28Bot', C, 'room', 'duel', text)
            method, data = sent[-1]
            self.assertEqual(method, 'sendMessage')
            self.assertEqual(data['text'], '❄ User 1 вызывает User 2 на снежную дуэль · 5 000 ₽\nВызов сгорит через 10 мин')
            self.assertEqual(data['reply_markup']['inline_keyboard'], [[
                {'text': 'Принять', 'url': f'https://t.me/P28Bot?startapp=room_p28_duel_{did}'},
                {'text': 'Отказаться', 'callback_data': f'duel:no:{did}'}]])
            self.assertEqual(duel.row(self.db, did)['msg'], 77)
            self.api('2', 'accept', id=did)
            edit = [x for x in self.db.execute("SELECT game,text FROM club_messages WHERE game='duelx'")][-1]
            server.report10(self.db, 'P28Bot', C, 'room', edit[0], edit[1])
            method, data = sent[-1]
            self.assertEqual((method, data['message_id']), ('editMessageText', 77))
            self.assertIn('User 2 принял(а) вызов', data['text'])
            self.assertNotIn('reply_markup', data)
            o = self.challenge('3', None, 1000)
            server.report10(self.db, 'P28Bot', C, 'room', 'duel', [x for x in self.posts() if x.startswith(f'[DUEL:{o}]')][-1])
            self.assertEqual(sent[-1][1]['reply_markup']['inline_keyboard'][0][1], {'text': 'Отменить', 'callback_data': f'duel:no:{o}'})
        # The deep link opens the Mini App: the server strips the suffix like every other section.
        self.assertIn('duel_[0-9]+', server.signed.__code__.co_consts.__repr__() + json.dumps(server.signed.__doc__ or ''))

    def test_group_message_handler(self):
        sent = []

        def telegram(method, data):
            sent.append((method, data))
            return {'message_id': 1}
        self.db.commit()
        with patch.object(server, 'telegram', telegram), patch('time.time', return_value=self.now):
            hello = self.message('4', 'привет')
            hello['from']['username'] = 'Vlad'
            self.assertFalse(server.duel_message(hello, 'P28Bot'))
            self.assertTrue(server.duel_message(self.message('1', '/дуэль 5000 @vlad'), 'P28Bot'))
            self.assertTrue(server.duel_message(self.message('1', '/duel@OtherBot 5000 @vlad'), 'P28Bot'))
            self.assertTrue(server.duel_message(self.message('2', '/дуэль'), 'P28Bot'))
        with closing(server.connect()) as db:
            rows = db.execute('SELECT a,b,stake FROM season_duel').fetchall()
        self.assertEqual(rows, [('1', '4', 5000)])
        self.assertEqual(len(sent), 1)                          # only the error reply; the challenge goes through the queue
        self.assertIn('Напиши ставку', sent[0][1]['text'])


class Circle(Duels):
    """Турнир дня, «Дуэльный круг»: free duels on snowballs, first meeting of a pair counts, best two."""

    def setUp(self):
        super().setUp()
        self.now = at(1, 20, 30)

    def tour_duel(self, a, b, rounds, t):
        out = self.api(a, 'challenge', t, to=b, tour=True)
        did = out['mine'][0]['id']
        self.assertEqual(out['mine'][0]['stake'], 0)
        self.api(b, 'accept', t, id=did)
        return self.play(did, rounds, a=a, b=b, t=t)

    def rows(self):
        return {r['u']: r for r in tourney.standings(self.db, C, tourney.day(self.now))}

    def test_free_and_first_meeting_only(self):
        total = self.money()
        st = self.tour_duel('1', '2', [HIT_A] * 3, self.now)
        self.assertEqual((st['winner'], st['tourPts'], st['pay']), ('1', {'1': 2, '2': 0}, {'1': 0, '2': 0}))
        self.assertEqual(self.money(), total)                   # snowballs, not rubles
        self.assertIn('Турнир дня, дуэльный круг: User 1 +2, User 2 +0', self.duel_posts()[-1])
        # The colluders play again and again: nothing more counts this evening.
        for i in range(3):
            st = self.tour_duel('2', '1', [((0, 2, False), (1, 0, False))] * 3, self.now + 100 * (i + 1))
            self.assertEqual(st['winner'], '2')
            self.assertIsNone(st['tourPts'])
        self.assertIn('эта пара уже встречалась сегодня', self.duel_posts()[-1])
        rows = self.rows()
        self.assertEqual((rows['1']['duel']['points'], rows['2']['duel']['points']), (2, 0))
        self.assertEqual(rows['1']['duel']['played'], 1)
        # Other opponents count: win 2, tie 1 each, best two duels, at most 4 points.
        self.tour_duel('1', '3', [MISS] * 5, self.now + 1000)
        self.assertEqual(self.rows()['3']['duel']['points'], 1)
        self.assertEqual(self.rows()['1']['duel']['points'], 3)
        self.tour_duel('1', '4', [HIT_A] * 3, self.now + 1100)
        r = self.rows()['1']
        self.assertEqual(r['duel'], dict(points=4, played=3, counted=2, wins=2, max=4))
        self.assertEqual((r['total'], r['bonus'], r['matches'], r['eligible']), (4, 0, 0, False))   # no variety bonus, no eligibility
        self.assertEqual(self.snow('1', 'game'), 0)             # tournament duels give no regular season bonuses

    def test_duels_do_not_make_a_player_eligible(self):
        tourney.record(self.db, C, 'uno', 1, list('123'), [['1'], ['2'], ['3']], {u: 'User ' + u for u in '123'}, self.now)
        self.tour_duel('1', '2', [HIT_A] * 3, self.now)
        r = self.rows()['1']
        self.assertEqual((r['total'], r['eligible']), (5 + 3 + 2, False))
        tourney.record(self.db, C, 'bag', 2, list('123'), [['1'], ['2'], ['3']], {u: 'User ' + u for u in '123'}, self.now)
        r = self.rows()['1']
        self.assertEqual((r['best'], r['total'], r['eligible']), ({'uno': 5, 'bag': 5}, 5 + 5 + 6 + 2, True))
        self.assertIn('дуэли 2', tourney.line(r))
        info = tourney.info(self.db, C, '1', self.now)
        self.assertEqual(info['duel']['max'], 4)
        self.assertIn('bag', info['games'] if isinstance(info['games'], dict) else dict(info['games']))

    def test_outside_the_evening(self):
        with self.assertRaisesRegex(ValueError, '20:00 до 23:00'):
            self.api('1', 'challenge', at(1, 19, 59), to='2', tour=True)
        out = self.api('1', 'challenge', at(1, 22, 55), to='2', tour=True)
        did = out['mine'][0]['id']
        with self.assertRaisesRegex(ValueError, 'закрыт в 23:00'):
            self.api('2', 'accept', at(1, 23, 1), id=did)

    def test_group_tour_command(self):
        with patch('time.time', return_value=self.now):
            self.assertEqual(duel.command(self.db, C, Group.message(self, '1', '/дуэль турнир', reply='2')), '')
        d = duel.row(self.db, bank.first(self.db, 'SELECT max(id) FROM season_duel'))
        self.assertEqual((d['tour'], d['stake'], d['b']), (1, 0, '2'))
        self.assertIn('Турнир дня, бесплатно', self.posts()[-1])


if __name__ == '__main__':
    unittest.main()
