"""Offline casino scenes using the real club template and deterministic server steps."""
import unittest
from unittest.mock import patch

import casino
import test_p30_ui as ui


class CasinoScenes(unittest.TestCase):
    setUpClass = classmethod(ui.Responsive.setUpClass.__func__)
    tearDownClass = classmethod(ui.Responsive.tearDownClass.__func__)
    open = ui.Responsive.open

    def screen(self, draws=(), width=390, motion='reduce', enable=True):
        page, errors = self.open('club', width, motion)
        page.set_default_timeout(6500)
        self.calls = []
        self.game = dict(rev=1, history=[], round=None, stakes=casino.STAKES,
                         plinko=casino.PLINKO, balance=5000)
        random_numbers = iter(draws)

        def respond(route):
            a = route.request.post_data_json
            self.assertEqual((a['op'], a['rules']), ('arcade', 21))
            if a['action'] != 'view':
                self.calls.append(a)
                self.assertEqual(a['rev'], self.game['rev'])
                with patch.object(casino, 'randbelow', side_effect=random_numbers):
                    casino.step(self.game, a['action'], a.get('arg'), a.get('risk'))
                self.game['rev'] += 1
            route.fulfill(json=self.game)

        page.route('**/bank-api', respond)
        if motion != 'reduce':
            page.evaluate("""() => {
                document.body.classList.remove('low')
                document.body.dataset.level='normal'
            }""")
        page.evaluate("()=>arcade13('arc:view')")
        if motion == 'reduce':
            self.assertEqual(page.locator('canvas.casino47').count(), 0)
            if enable:
                page.locator('#casinoMode47[aria-pressed=false]').tap()
        self.page = page
        if enable:
            self.rendered('flight', 1)
        self.addCleanup(lambda: self.assertEqual(errors, []))

    def tap(self, action):
        self.page.locator(f'[data-a="arc:{action}"]').tap()

    def rendered(self, mode, rev):
        canvas = self.page.locator(f'#stage13 canvas.casino47[data-mode="{mode}"][data-revision="{rev}"]')
        canvas.wait_for()
        self.assertEqual(self.page.locator('canvas.casino47').count(), 1)
        self.assertEqual(canvas.get_attribute('aria-hidden'), 'true')
        self.assertTrue(canvas.evaluate("""e=>e.width>0 && e.height>0 &&
          getComputedStyle(e).pointerEvents==='none' && e.parentNode.classList.contains('surface47')"""))
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'))
        return canvas

    def test_dice_and_slots_use_returned_faces_and_keep_controls(self):
        self.screen([2, 4, 5, 0, 3], width=320)
        self.tap('mode:dice')
        initial = self.rendered('dice', 1).screenshot()
        self.tap('start')
        rolled = self.rendered('dice', 2)
        self.assertEqual(self.game['history'][0]['path'], [3, 5])
        self.assertIn('Сумма 8', self.page.locator('#stage13 center').inner_text())
        self.assertNotEqual(initial, rolled.screenshot())
        self.assertEqual(rolled.get_attribute('data-moving'), 'false')
        self.tap('mode:slots')
        self.tap('start')
        self.rendered('slots', 3)
        self.assertEqual(self.page.locator('.reel13 b').all_text_contents(), ['🍀', '🍒', '🍋'])
        self.page.locator('#casinoMode47').tap()
        self.assertEqual(self.page.locator('canvas.casino47,.surface47').count(), 0)
        self.assertEqual(self.page.locator('.reel13').first.evaluate('e=>getComputedStyle(e).opacity'), '1')
        self.assertEqual([a['action'] for a in self.calls], ['dice', 'slots'])

    def test_mine_native_buttons_keyboard_trap_and_resize(self):
        self.screen([8, 0], width=320)
        self.tap('mode:mine')
        self.tap('start')
        canvas = self.rendered('mine', 2)
        width = canvas.evaluate('e=>e.width')
        self.assertEqual(self.page.locator('button.tile13').count(), 16)
        self.tap('dig:11')
        self.rendered('mine', 3)
        self.page.set_viewport_size(dict(width=430, height=850))
        self.page.wait_for_function('w=>document.querySelector(".casino47").width>w', arg=width)
        self.assertEqual(self.page.locator('.tile13.gem').count(), 1)
        self.page.get_by_role('button', name='Открыть клетку 1', exact=True).press('Enter')
        self.rendered('mine', 4)
        self.assertEqual(self.page.locator('.tile13.boom').count(), 1)
        self.assertEqual(self.page.locator('button.tile13').count(), 0)
        self.assertEqual([a['arg'] for a in self.calls], [100, 11, 0])

    def test_flight_data_and_closing_releases_surface(self):
        self.screen([0])
        self.tap('start')
        self.rendered('flight', 2)
        self.tap('route:1')
        self.rendered('flight', 3)
        self.assertIn('этап 1 из 6', self.page.locator('.sky13 small').text_content())
        self.assertIn('180', self.page.locator('[data-a="arc:take"]').inner_text())
        self.tap('take')
        self.rendered('flight', 4)
        self.page.locator('#dialog [data-a="close"]').tap()
        self.page.locator('canvas.casino47').wait_for(state='detached')
        self.assertEqual([a['action'] for a in self.calls], ['flight', 'route', 'take'])

    def test_plinko_concurrent_paths_keep_html_pockets(self):
        self.screen([0]*12 + [1]*12, motion='no-preference')
        self.tap('mode:plinko')
        self.tap('risk:high')
        self.tap('start')
        self.rendered('plinko', 2)
        self.page.locator('.casino47[data-moving=true]').wait_for()
        self.tap('start')
        self.rendered('plinko', 3)
        self.page.locator('.casino47[data-moving=false]').wait_for()
        self.page.wait_for_function('()=>C13.pending===0')
        self.assertEqual(self.page.locator('.pockets13 .hit').all_text_contents(), ['160', '160'])
        self.assertEqual([a['risk'] for a in self.calls], ['high', 'high'])
        self.assertEqual(self.page.locator('.plinko13>i').count(), 102)

    def test_enter_3d_during_a_native_drop(self):
        self.screen([0, 1]*6, motion='no-preference')
        self.tap('mode:plinko')
        self.page.locator('#casinoMode47').tap()
        self.tap('start')
        ball = self.page.locator('.ball13')
        ball.evaluate('e=>e.getAnimations()[0].pause()')
        self.page.locator('#casinoMode47').tap()
        self.rendered('plinko', 2)
        self.assertEqual(ball.evaluate('e=>getComputedStyle(e).opacity'), '1')
        ball.evaluate('e=>e.getAnimations()[0].finish()')
        self.page.wait_for_function('()=>C13.pending===0')
        self.assertEqual(self.page.locator('.pockets13 .hit').all_text_contents(), ['0,5'])
        self.assertEqual(len(self.calls), 1)

    def test_context_loss_and_restore_during_a_round(self):
        self.screen([0])
        self.tap('start')
        self.rendered('flight', 2).evaluate("""e=>{
            window.savedCanvas=e
            const gl=e.getContext('webgl2')||e.getContext('webgl')
            window.lose=gl.getExtension('WEBGL_lose_context')
            if(lose)lose.loseContext()
            else e.dispatchEvent(new Event('webglcontextlost',{cancelable:true}))
        }""")
        self.page.locator('canvas.casino47').wait_for(state='detached')
        self.assertEqual(self.page.locator('.surface47,canvas.casino47').count(), 0)
        self.tap('route:0')
        self.page.locator('[data-a="arc:take"]').wait_for()
        self.page.evaluate("()=>lose?lose.restoreContext():savedCanvas.dispatchEvent(new Event('webglcontextrestored'))")
        self.rendered('flight', 3)
        self.assertEqual([a['action'] for a in self.calls], ['flight', 'route'])

    def test_no_webgl_keeps_2d_and_retries_without_new_request(self):
        self.screen(enable=False)
        self.page.evaluate("""()=>{
          const get=window.originalGet=HTMLCanvasElement.prototype.getContext
          HTMLCanvasElement.prototype.getContext=function(k,...args){
            return k.includes('webgl')?null:get.call(this,k,...args)
          }
        }""")
        self.page.locator('#casinoMode47').tap()
        self.page.get_by_text('3D недоступно · Повторить').wait_for()
        self.assertTrue(self.page.locator('[data-a="arc:start"]').is_enabled())
        self.assertEqual(self.page.locator('.surface47,canvas.casino47').count(), 0)
        self.page.evaluate('()=>{HTMLCanvasElement.prototype.getContext=window.originalGet}')
        self.page.locator('#casinoMode47').tap()
        self.rendered('flight', 1)
        self.assertFalse(self.calls)
