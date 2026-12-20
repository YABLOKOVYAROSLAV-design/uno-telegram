"""Deterministic game-rule regressions; no production DB, network or wallet."""
import json
import unittest
from unittest.mock import patch

import game
import club


def uno(hands, top='r5', turn='a', deck=None, **extra):
    s = game.lobby()
    s.update(phase='game', players=list(hands), names={p:p for p in hands},
             hands={p:list(h) for p,h in hands.items()}, pile=[top], color=top[0],
             turn=turn, deck=list(deck or ['g1','b1','y1','r1']), direction=1,
             penalty=0, forced=None)
    s.update(extra)
    return s


def move(s, p, op, **args):
    game.act(s,p,p,dict(op=op,**args))


class UnoRules(unittest.TestCase):
    def test_group_discard_and_top_color(self):
        s=uno({'a':['r5','b5','g5','y9'],'b':['b2'],'c':['r1']})
        move(s,'a','play',cards=['r5','b5','g5'],uno=True)
        self.assertEqual(s['pile'][-3:],['r5','b5','g5'])
        self.assertEqual((s['color'],s['turn'],s['hands']['a']),('g','b',['y9']))
        self.assertIsNone(s['pending'])

    def test_fixed_penalty_transfer_and_draw_skip(self):
        for size,first,translated,wrong in [(2,'rD','bD','wF'),(4,'wF','wF','bD')]:
            with self.subTest(penalty=size):
                s=uno({'a':[first,'r7'],'b':[translated,'b1'],'c':['g2'], 'd':['y2']},
                      deck=['r2','b3','g4','y5','r6','b7'])
                move(s,'a','play',cards=[first],color='g',uno=True)
                self.assertEqual(s['penalty'],size)
                bad=uno({'a':[first,'r7'],'b':[wrong,'b1'],'c':['g2']},turn='b',penalty=size)
                with self.assertRaises(ValueError):
                    move(bad,'b','play',cards=[wrong],color='g')
                move(s,'b','play',cards=[translated],color='r',uno=True)
                self.assertEqual(s['penalty'],size)
                for i in range(size):
                    self.assertEqual(s['turn'],'c')
                    move(s,'c','draw')
                    if i<size-1:self.assertEqual(s['remaining'],size-i-1)
                self.assertEqual((len(s['hands']['c']),s['turn'],s['penalty']),(size+1,'d',0))
                self.assertNotIn('remaining',s)

    def test_wild_four_anytime(self):
        s=uno({'a':['r2','wF','g7'],'b':['y7'],'c':['g1']})
        move(s,'a','play',cards=['wF'],color='b')
        self.assertEqual((s['penalty'],s['color'],s['turn']),(4,'b','b'))

    def test_draw_until_playable_and_forced(self):
        s=uno({'a':['g2'],'b':['y4'],'c':['b7']},deck=['r2','g7','y8'])
        move(s,'a','draw')
        self.assertEqual((s['turn'],s['forced']),('a',None))
        move(s,'a','draw')
        self.assertEqual((s['turn'],s['forced']),('a',None))
        move(s,'a','draw')
        self.assertEqual((s['turn'],s['forced']),('a','r2'))
        move(s,'a','play',cards=['r2','g2'])
        self.assertEqual(s['turn'],'b')

    def test_uno_catch_window(self):
        s=uno({'a':['r5','g2'],'b':['r7','b4'],'c':['r8','g3']})
        move(s,'a','play',cards=['r5'])
        self.assertEqual(s['pending'],'a')
        move(s,'b','catch')
        self.assertEqual(len(s['hands']['a']),3)
        with self.assertRaisesRegex(ValueError,'Все объявили'):
            move(s,'c','catch')
        s=uno({'a':['r5','g2'],'b':['r7','b4'],'c':['r8','g3']})
        move(s,'a','play',cards=['r5'])
        move(s,'b','play',cards=['r7'],uno=True)
        with self.assertRaises(ValueError):
            move(s,'c','catch')
        self.assertEqual(s['hands']['a'],['g2'])

    def test_ffa_places_continue_until_last(self):
        s=uno({'a':['r5'],'b':['r7'],'c':['r8','g3']})
        move(s,'a','play',cards=['r5'],uno=True)
        self.assertEqual((s['phase'],s['places'],s['turn']),('game',['a'],'b'))
        move(s,'b','play',cards=['r7'],uno=True)
        self.assertEqual((s['phase'],s['places']),('done',['a','b','c']))
        self.assertEqual(s['hands']['c'],['r8','g3'])

    def test_duo_ends_only_after_both_partners_finish(self):
        s=uno({'a':['r5'],'b':['r7','g2'],'c':['r5'],'d':['r8','g3']},
              mode='duo',teams={'a':0,'b':1,'c':0,'d':1})
        move(s,'a','play',cards=['r5'],uno=True)
        self.assertEqual(s['phase'],'game')
        move(s,'b','play',cards=['r7'],uno=True)
        # c can play a matching color despite the different number.
        move(s,'c','play',cards=['r5'],uno=True)
        self.assertEqual((s['phase'],s['winners']),('done',['a','c']))

    def test_deck_conservation_after_json_restore(self):
        s=game.lobby()
        for p in ['a','b','c','d']:move(s,p,'join')
        move(s,'a','start')
        s['rev']=17
        loaded=json.loads(json.dumps(s))
        self.assertEqual(loaded,s)
        self.assertEqual(len(loaded['deck'])+len(loaded['pile'])+sum(map(len,loaded['hands'].values())),108)
        self.assertEqual(loaded['rev'],17)


class OtherTables(unittest.TestCase):
    def durak(self, hands, variant='pass'):
        ps=list(hands)
        s=dict(ps=ps,names={p:p for p in ps},_hands={p:list(h) for p,h in hands.items()},
               _deck=[],trump='6♥',active=ps[:],out=[],discard=0,log=[],
               stake=100,variant=variant,phase='game')
        club.durak_round(s,ps[0],ps[1])
        return s

    def test_durak_transfer(self):
        s=self.durak({'a':['7♣','9♣','K♠'],'b':['7♦','8♣','Q♠'],'c':['8♦','9♦','T♦']})
        club.godurak(s,'a','atk:7♣',{})
        self.assertIn('send:7♦',club.durak_ops(s,'b'))
        club.godurak(s,'b','send:7♦',{})
        self.assertEqual((s['defender'],s['turn']),('c','c'))
        self.assertEqual(s['pairs'],[['7♣',None],['7♦',None]])

    def test_durak_cards_wait_for_explicit_beaten_and_take(self):
        s=self.durak({'a':['7♣','9♣','K♠'],'b':['8♣','Q♠','6♥']},'normal')
        club.godurak(s,'a','atk:7♣',{})
        club.godurak(s,'b','beat:8♣:0',{})
        self.assertEqual(s['pairs'],[['7♣','8♣']])
        self.assertEqual(s['discard'],0)
        self.assertIn('pass',club.durak_ops(s,'a'))
        club.godurak(s,'a','pass',{})
        self.assertEqual((s['pairs'],s['discard']),([],2))
        s=self.durak({'a':['7♣','9♣','K♠'],'b':['8♣','Q♠','6♥']},'normal')
        club.godurak(s,'a','atk:7♣',{})
        club.godurak(s,'b','take',{})
        if s['pairs']:club.godurak(s,'a','pass',{})
        self.assertIn('7♣',s['_hands']['b'])
        self.assertEqual(s['discard'],0)

    def test_poker_side_pots_conservation(self):
        s=dict(ps=['a','b','c'],names={p:p for p in 'abc'},stake=100,
               _hands={'a':['A♠','A♦'],'b':['K♠','K♦'],'c':['Q♠','Q♦']},
               board=['2♣','3♦','7♠','9♥','J♣'],stack={'a':70,'b':40,'c':0},
               bets={'a':30,'b':60,'c':100},fold=[],dealer='a',log=[])
        club.poker_end(s)
        self.assertEqual(s['paid'],{'a':160,'b':100,'c':40})
        self.assertEqual(s['refund']['c'],40)
        self.assertEqual(sum(s['paid'].values()),300)

    def test_poker_tie_no_suit_advantage(self):
        s=dict(ps=['a','b'],names={'a':'a','b':'b'},stake=100,
               _hands={'a':['2♦','3♦'],'b':['2♣','3♣']},
               board=['T♠','J♠','Q♠','K♠','A♠'],stack={'a':0,'b':0},
               bets={'a':100,'b':100},fold=[],dealer='a',log=[])
        club.poker_end(s)
        self.assertEqual(s['paid'],{'a':100,'b':100})
        self.assertEqual(set(s['winners']),{'a','b'})

    def test_21_scoring_and_payments(self):
        s=dict(ps=['a','b','c'],names={p:p for p in 'abc'},stake=100,
               _hands={'a':['T♠','T♦'],'b':['9♠','8♦'],'c':['A♠','A♦','2♣']},
               _bank=['9♥','8♥'],_deck=[],turn=None,log=[])
        club.advance21(s)
        self.assertEqual(s['paid'],{'a':200,'b':100,'c':0})
        self.assertEqual(s['winners'],['a'])
        self.assertGreater(club.power21({},['A♠','A♦']),club.power21({},['T♠','A♦']))
        self.assertEqual(club.score21({'black10':True},['A♠','9♦','5♣']),15)

    def test_backgammon_bar_and_doubles(self):
        row=[0]*25;opp=[0]*25
        row[24]=1;row[5]=1;opp[23-(24-2)]=2
        self.assertEqual(list(club.single(row,opp,2)),[])
        opp[23-(24-2)]=1
        moves=list(club.single(row,opp,2))
        self.assertEqual([(i,j) for i,j,*_ in moves],[(24,22)])
        self.assertEqual(moves[0][3][24],1)
        s=dict(ps=['a','b'],names={'a':'a','b':'b'},log=[],rows={'a':[0]*25,'b':[0]*25})
        with patch.object(club.rng,'randint',return_value=3):
            club.gonard(s,'a','roll',{})
        self.assertEqual(s['dice'],[3]*4)

if __name__=='__main__':unittest.main()
