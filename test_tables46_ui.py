"""Use the real club projection with isolated SQLite and a local-only browser."""
import unittest
from contextlib import closing

import club
import test_p30_ui as ui
import test_p31_ui as uno
import test_business
from test_business import C


def game_state(k):
    s=club.table(k)
    s.update(ps=['1','2'],names={'1':'Вера','2':'Даниил'},phase='game',rev=10,tour=False)
    if k=='poker':
        club.startpoker(s)
        s.update(board=['J♥','A♣','T♦'],turn='1',bets={'1':125,'2':165},
                 round={'1':0,'2':40},price=40,_hands={'1':['Q♥','K♠'],'2':['3♣','6♠']})
    if k=='durak':
        club.startdurak(s)
        club.durak_round(s,'2','1')
        s.update(turn='1',mode='defend',pairs=[['6♣',None],['Q♦','K♦']],trump='9♥',
                 _hands={'1':['7♣','9♠','K♠','J♥','A♦'],'2':['T♠','8♣']})
    if k=='21':
        s.update(stake=100,black10=True,turn='1',_bank=['K♣','5♣'],_deck=['3♠','A♣','9♦'],
                 _hands={'1':['8♦','8♣'],'2':['6♠','9♣']})
    if k=='nard':
        club.startnard(s)
        s.update(turn='1',dice=[3,5],rolled=[3,5])
    return s


class LiveTables(unittest.TestCase):
    setUpClass=classmethod(ui.Responsive.setUpClass.__func__)
    tearDownClass=classmethod(ui.Responsive.tearDownClass.__func__)
    open=ui.Responsive.open

    def setUp(self):
        self.g=test_business.Business()
        self.addCleanup(self.g.doCleanups)
        self.g.setUp()

    def screen(self,k,width=390,player='1',state=None,motion='reduce'):
        state=state or game_state(k)
        def view():
            with closing(self.g.connect()) as db:
                return club.view(db,C,state,player)
        p,errors=self.open('club',width,motion)
        # Exercise automatic 3D with an explicit normal graphics profile even
        # on two-core CI runners where the club defaults to battery saver.
        if motion=='no-preference':
            p.evaluate("localStorage.setItem('28v7.quality','normal')")
        calls=[]
        def table(route):
            a=route.request.post_data_json
            if a['op']=='view':
                route.fulfill(json={'same':True} if a.get('rev')==state['rev'] else view())
                return
            calls.append(a)
            if a['op'] not in club.legal(state,player) or a['rev']!=state['rev']:
                return route.fulfill(json={'error':'Ход уже изменился'})
            if k=='nard':
                club.gonard(state,player,a['op'],a)
            elif k=='durak':
                club.godurak(state,player,a['op'],a)
            elif k=='21':
                club.go21(state,player,a['op'],a)
            elif k=='poker':
                club.gopoker(state,player,a['op'],a)
            state['rev']+=1
            route.fulfill(json=view())
        p.route('**/table',table)
        p.evaluate('k=>openTable(k)',k)
        p.locator('#play').wait_for(timeout=7000)
        return p,errors,calls

    def live(self,p,auto=False):
        p.set_default_timeout(10000)
        if not auto:
            p.locator('#mode46[aria-pressed=false]').tap()
        p.locator('canvas.table46[data-revision]').wait_for()
        self.assertEqual(p.locator('.table46').count(),1)
        self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        self.assertTrue(p.locator('.table46').evaluate("e=>e.width>0&&e.height>0&&getComputedStyle(e).pointerEvents==='none'"))

    def test_poker_call_reveals_next_card_only_when_authorized(self):
        state=game_state('poker')
        state['acted']={'2':40}
        state['_deck']=['7♦','9♥','5♣','2♣']
        p,errors,calls=self.screen('poker',320,state=state)
        self.live(p)
        self.assertEqual(p.locator('.table46').get_attribute('data-cards'),'3')
        self.assertEqual(p.locator('.hand [data-face]').count(),2)
        p.locator('[data-a="!call"]').tap()
        p.locator('.table46[data-revision="11"][data-cards="4"]').wait_for()
        self.assertEqual([a['op'] for a in calls],['call'])
        self.assertEqual(state['board'][-1],'5♣')
        self.assertIn('330',p.locator('.bank').inner_text())
        self.assertFalse(errors)

    def test_poker_spectator_no_hand_or_moves(self):
        p,errors,calls=self.screen('poker',360,player='3')
        self.live(p)
        self.assertEqual(p.locator('.table46').get_attribute('data-held'),'0')
        self.assertEqual(p.locator('.hand,.sticky [data-a]').count(),0)
        self.assertEqual(p.locator('[data-face="3♣"],[data-face="6♠"],[data-face="K♠"]').count(),0)
        self.assertFalse(errors+calls)

    def test_durak_target_and_toggle_keep_selection(self):
        p,errors,calls=self.screen('durak',320)
        self.live(p)
        p.locator('[data-a="card:7♣"]').tap()
        p.locator('.pair.target').wait_for()
        p.locator('#mode46').tap()
        self.assertEqual(p.locator('.table46').count(),0)
        self.assertEqual(p.locator('.hand .picked').get_attribute('data-face'),'7♣')
        self.live(p)
        p.locator('.pair.target').tap()
        p.locator('.table46[data-revision="11"]').wait_for()
        self.assertEqual([a['op'] for a in calls],['beat:7♣:0'])
        self.assertEqual(p.locator('.pair').count(),2)
        self.assertEqual(p.locator('.hand [data-face="7♣"]').count(),0)
        self.assertFalse(errors)

    def test_blackjack_split_confirm_and_hidden_bank(self):
        p,errors,calls=self.screen('21',390)
        self.live(p)
        p.locator('[data-a="!split"]').tap()
        self.assertFalse(calls)
        p.locator('[data-a="sure:split"]').tap()
        p.locator('.table46[data-revision="11"]').wait_for()
        self.assertEqual(p.locator('.felt .mini .pc').count(),2)
        self.assertEqual(p.locator('.felt [data-face="5♣"]').count(),0)
        self.assertEqual([a['op'] for a in calls],['split'])
        self.assertFalse(errors)

    def test_nard_legal_move_and_undo(self):
        p,errors,calls=self.screen('nard',360)
        self.live(p)
        p.locator('[data-a="pt:7"]').tap()
        p.locator('.dest[data-a="pt:4"]').tap()
        p.locator('.table46[data-revision="11"]').wait_for()
        self.assertEqual(p.locator('[data-a="pt:4"] .stone').count(),1)
        p.locator('[data-a="!undo"]').tap()
        p.locator('.table46[data-revision="12"]').wait_for()
        self.assertEqual(p.locator('[data-a="pt:4"] .stone').count(),0)
        self.assertEqual([a['op'] for a in calls],['mv:7:4:3','undo'])
        self.assertFalse(errors)

    def test_long_nard_and_resize(self):
        state=game_state('nard')
        state['long10']=True
        club.startnard(state)
        p,e,calls=self.screen('nard',320,state=state)
        self.live(p)
        self.assertEqual(p.locator('.point[aria-label*="шашек 15"]').count(),2)
        p.set_viewport_size(dict(width=430,height=850))
        p.wait_for_function("document.querySelector('.table46').width>560")
        self.assertFalse(e+calls)

    def test_automatic_scene_loss_preserves_moves(self):
        p,e,calls=self.screen('21',390,motion='no-preference')
        self.live(p,auto=True)
        p.eval_on_selector('canvas.table46',"el=>el.dispatchEvent(new Event('webglcontextlost',{cancelable:true}))")
        p.locator('.error46').wait_for()
        self.assertEqual(p.locator('.live46,canvas.table46').count(),0)
        p.locator('[data-a="!hit"]').tap()
        p.locator('.hand .pc').nth(2).wait_for()
        self.assertEqual([a['op'] for a in calls],['hit'])
        self.assertFalse(e)

    def test_uno_penalty_draw_and_cleanup(self):
        u=uno.ActiveUno()
        self.addCleanup(u.doCleanups)
        u.browser=self.browser
        state=uno.fixture(['g7','wF','b1'],top='rD',penalty=2)
        p,e,calls,_=u.open(state,320,568)
        self.live(p)
        for rev in [8,9]:
            p.locator('#deck').tap()
            p.locator(f'.table46[data-revision="{rev}"]').wait_for()
        self.assertEqual([a['op'] for a in calls],['draw','draw'])
        p.evaluate('()=>{s.paused=true; render()}')
        self.assertEqual(p.locator('.live46,#mode46,canvas.table46').count(),0)
        self.assertFalse(e)

    def test_uno_group_then_toggle(self):
        u=uno.ActiveUno()
        self.addCleanup(u.doCleanups)
        u.browser=self.browser
        state=uno.fixture(['r5','b5','g5','y9'])
        p,e,calls,_=u.open(state,390,780)
        self.live(p)
        for i in [0,1,2]:p.locator(f'#hand [data-idx="{i}"]').tap()
        p.locator('#shout').tap()
        p.locator('#playControl button').tap()
        p.locator('.table46[data-revision="8"]').wait_for()
        p.locator('#mode46').tap()
        self.assertEqual(calls[-1]['cards'],['r5','b5','g5'])
        self.assertEqual(p.locator('#pile .card:last-child').get_attribute('aria-label'),'Зелёный 5')
        self.assertFalse(e)

    def test_long_hand_scroll_and_single_request(self):
        state=game_state('durak')
        state['_hands']['1']=['6♦','7♣','7♦','8♣','9♠','K♠','J♥','A♦','Q♠','K♣','T♣','T♥']
        p,errors,calls=self.screen('durak',320,state=state)
        self.live(p)
        p.eval_on_selector('.hand','h=>{h.scrollLeft=h.scrollWidth}')
        p.locator('.hand [data-face="J♥"]').tap()
        p.locator('.pair.target').tap()
        p.locator('.table46[data-revision="11"][data-held="11"]').wait_for()
        self.assertEqual([a['op'] for a in calls],['beat:J♥:0'])
        self.assertFalse(errors)

    def test_no_webgl_fallback_and_reentry(self):
        p,errors,calls=self.screen('poker',390)
        p.evaluate("""()=>{
          const get=HTMLCanvasElement.prototype.getContext
          HTMLCanvasElement.prototype.getContext=function(k,...args){
           return k.includes('webgl')?null:get.call(this,k,...args)
          }
        }""")
        p.locator('#mode46').tap()
        p.locator('.error46').wait_for()
        self.assertEqual(p.locator('.live46,.table46').count(),0)
        self.assertTrue(p.locator('[data-a="!call"]').is_enabled())
        self.assertFalse(errors+calls)
