"""Offline active-game checks; fake HTTP transport, real UNO rules and UI."""
from copy import deepcopy
import ast
import json
import os
from pathlib import Path
import shutil
import unittest

from playwright.sync_api import sync_playwright, expect
import game
from test_p30_ui import render_template, STUB

ROOT = Path(__file__).parent
NOW = 1797732000


def fixture(hand, top='r5', penalty=0, **extra):
    s=game.lobby()
    s.update(phase='game', players=['a','b','c'], names={'a':'Играющий','b':'Соперник с длинным именем','c':'Друг'},
             hands={'a':list(hand),'b':['r7','b4','g6'],'c':['y8','r9','g3']},
             pile=[top], color=top[0], direction=1, turn='a', penalty=penalty,
             forced=None, deck=['y6','r6','b6','y2','g8','r8'], rev=7, events=[],
             turnSince=NOW, seconds=60)
    s.update(extra)
    return s


def project(state):
    tree=ast.parse((ROOT/'server.py').read_text())
    fn=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='public_uno_state')
    env={}
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'<view>','exec'),env)
    v=env['public_uno_state'](state,'a')
    v.update(me='a', hand=state['hands']['a'], counts={p:len(h) for p,h in state['hands'].items()},
             top=state['pile'][-1],previous=state['pile'][-3:-1],deckSize=len(state['deck']),
             confirmEnd=game.pending_finish(state),date='2026-12-20',serverNow=NOW+1,
             scores=[],avatars={},titles={p:'Господин' for p in state['players']},
             online=state['players'],levels={},equip={},completed=0,watching=False,queued=False,
             forced=state.get('forced') if state['turn']=='a' else None)
    return v


class ActiveUno(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw=sync_playwright().start()
        path=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        cls.browser=cls.pw.chromium.launch(**({'executable_path':path} if path else {}))

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, state, width=320, height=700, motion='reduce'):
        page=self.browser.new_page(viewport={'width':width,'height':height},
            is_mobile=True,has_touch=True,reduced_motion=motion)
        self.addCleanup(page.close)
        page.add_init_script("localStorage.setItem('club-prefs', JSON.stringify({quality:'medium',fx:false,sound:false,quiet:false}))")
        errors=[];sent=[];transport={'stale':None,'stale_served':False}
        page.on('pageerror',lambda exc:errors.append(str(exc)))
        html=render_template('index')

        def route(r):
            req=r.request
            if req.url.startswith('https://p31.test/visual34/'):
                r.fulfill(path=ROOT/'visual34'/req.url.rsplit('/',1)[-1])
            elif 'telegram.org/js/' in req.url:
                r.fulfill(content_type='application/javascript',body=STUB)
            elif req.method=='POST' and req.url.endswith('/api'):
                a=req.post_data_json
                if a['op']=='view':
                    if transport['stale'] is not None:
                        v=transport['stale'];transport['stale']=None;transport['stale_served']=True
                    elif a.get('known')==state['rev']:
                        v={'unchanged':True,'serverNow':NOW+1}
                    else:v=project(state)
                else:
                    sent.append(a)
                    try:
                        assert a['rev']==state['rev'],(a['rev'],state['rev'])
                        before=len(state['hands']['a'])
                        game.act(state,'a','Играющий',a)
                        state['rev']+=1
                        ev=dict(id=state['rev'],op=a['op'],p='a',text=state['notice'],cards=a.get('cards',[]),color=state['color'])
                        if a['op']=='draw' and len(state['hands']['a'])>before:
                            ev.update(drawn=state['hands']['a'][-1],slot=len(state['hands']['a'])-1)
                        state['events'].append(ev);v=project(state)
                    except (ValueError,AssertionError) as e:
                        v={'error':str(e)}
                r.fulfill(json=v)
            elif req.url=='https://p31.test/arena':
                r.fulfill(content_type='text/html; charset=utf-8',body=html)
            else:r.abort()
        page.route('**/*',route)
        page.route_web_socket('**/*',lambda ws:ws.close())
        page.goto('https://p31.test/arena')
        expect(page.locator('#p31-turnbar')).to_be_visible(timeout=10000)
        expect(page.locator('#deck')).to_be_visible()
        return page,errors,sent,transport

    def test_mobile_active_layout(self):
        for width,height in [(320,568),(360,700),(390,780),(430,850)]:
            with self.subTest(width=width,height=height):
                state=fixture(['r5','b5','g5','y9','g3','r8','b7','y1','wC','wF','rD','y2'])
                page,errors,_,_=self.open(state,width,height)
                expect(page.locator('#p31-current')).to_have_text('Твой ход')
                expect(page.locator('#p31-color')).to_have_text('Красный')
                self.assertEqual(page.locator('#hand [data-idx]').count(),len(state['hands']['a']))
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width+1)
                for control in page.locator('#controls button:visible').all():
                    size=control.bounding_box()
                    self.assertGreaterEqual(size['width'],43.9)
                    self.assertGreaterEqual(size['height'],43.9)
                self.assertFalse(errors)
                page.close()

    def test_group_discard_animation_and_stale_view(self):
        state=fixture(['r5','b5','g5','y9'])
        initial=deepcopy(project(state))
        page,errors,sent,transport=self.open(state,390,780,'no-preference')
        page.evaluate("""() => {
          window.p31Flights = 0;
          new MutationObserver(() => {
            const layer = document.getElementById('p31-flight-layer');
            if (layer) window.p31Flights = Math.max(window.p31Flights, layer.childElementCount);
          }).observe(document.body, {subtree:true, childList:true});
        }""")
        for i in [0,1,2]:page.locator(f'#hand [data-idx="{i}"]').click()
        expect(page.locator('#playControl button')).to_have_attribute('aria-label','Сыграть 3 карты · следующий цвет — зелёный')
        page.locator('#shout').click()
        page.locator('#playControl button').click()
        expect(page.locator('#p31-color')).to_have_text('Зелёный')
        expect(page.locator('#p31-current')).to_contain_text('Соперник')
        self.assertEqual(sent[-1]['cards'],['r5','b5','g5'])
        self.assertEqual(state['pile'][-1],'g5')
        self.assertEqual(state['hands']['a'],['y9'])
        # The overlay is transient; the actual current pile is rendered before it ends.
        expect(page.locator('#pile .card:last-child')).to_have_attribute('aria-label','Зелёный 5')
        page.wait_for_function("window.p31Flights >= 3")
        page.wait_for_function("!document.getElementById('p31-flight-layer')")
        transport['stale']=initial
        import time
        until=time.monotonic()+8
        while not transport['stale_served'] and time.monotonic()<until:
            page.wait_for_timeout(100)
        self.assertTrue(transport['stale_served'])
        expect(page.locator('#p31-color')).to_have_text('Зелёный')
        expect(page.locator('#p31-current')).to_contain_text('Соперник')
        self.assertFalse(errors)

    def test_penalty_progress_and_reduced_motion(self):
        state=fixture(['g7','wF','b1'],top='rD',penalty=2)
        page,errors,sent,_=self.open(state)
        expect(page.locator('#p31-penalty')).to_have_text('Штраф +2 · осталось 2')
        expect(page.get_by_role('button',name='Перевести +2')).to_be_disabled()
        page.locator('#deck').click()
        expect(page.locator('#p31-penalty')).to_have_text('Штраф +2 · осталось 1')
        expect(page.locator('#deck')).to_have_attribute('aria-label','Взять 2 из 2')
        page.locator('#deck').click()
        expect(page.locator('#p31-penalty')).to_be_hidden()
        expect(page.locator('#p31-current')).to_contain_text('Соперник')
        self.assertEqual([x['op'] for x in sent],['draw','draw'])
        self.assertEqual(page.locator('#p31-flight-layer').count(),0)
        self.assertFalse(errors)

    def test_wild_palette_and_color(self):
        state=fixture(['wF','r5','y9'])
        page,errors,sent,_=self.open(state,320,568)
        page.locator('#hand [data-idx="0"]').click()
        expect(page.locator('#palette')).to_be_visible()
        page.locator('#choices').get_by_role('button',name='Синий',exact=True).click()
        expect(page.locator('#palette')).to_be_hidden()
        expect(page.locator('#playControl button')).to_have_attribute('aria-label','Сыграть 1 карту · следующий цвет — синий')
        page.locator('#playControl button').click()
        expect(page.locator('#p31-color')).to_have_text('Синий')
        expect(page.locator('#p31-penalty')).to_have_text('Штраф +4 · осталось 4')
        self.assertEqual(sent[-1]['color'],'b')
        self.assertFalse(errors)

if __name__=='__main__':unittest.main()

