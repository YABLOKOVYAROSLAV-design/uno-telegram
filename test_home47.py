"""Immersive home. Only synthetic club views, no network or production storage."""
import unittest
from unittest.mock import patch
import test_p30_ui as ui


class Home(unittest.TestCase):
    setUpClass = classmethod(ui.Responsive.setUpClass.__func__)
    tearDownClass = classmethod(ui.Responsive.tearDownClass.__func__)
    open = ui.Responsive.open

    def test_return_and_inbox(self):
        tables = {'durak': dict(n=2, phase='lobby', mine=True),
                  'poker': dict(n=3, phase='game', mine=True)}
        with patch.dict(ui.FIXTURES['club'], tables=tables, name='Алексей', economy=dict(title='Мастер')):
            p, errors = self.open('club', 320, 'reduce')
            self.assertEqual(p.locator('.rail9 button').all_text_contents(),
                             ['Главная', 'Игры', 'Город', 'Финансы', 'Профиль'])
            self.assertEqual(p.locator('.spotlight34').get_attribute('data-a'), 'go:poker')
            self.assertIn('Мастер',p.locator('#head').inner_text())
            self.assertEqual(p.locator('#club47 canvas').count(),0)
            p.get_by_role('button',name='Уведомления').click()
            self.assertIn('Покер',p.locator('dialog[open]').inner_text())
            self.assertFalse(errors)

    def test_foyer_and_full_room(self):
        p, errors = self.open('club', 390, 'reduce')
        p.set_default_timeout(10000)
        p.locator('#mode47').tap()
        p.locator('#club47 canvas').wait_for()
        p.reload()
        p.locator('#club47 canvas').wait_for()
        p.locator('#club47 canvas').evaluate("""c=>{
            c.dispatchEvent(new Event('webglcontextlost',{cancelable:true}))
            c.dispatchEvent(new Event('webglcontextrestored'))
        }""")
        p.locator('#club47 canvas').wait_for()
        self.assertEqual(p.locator('#club47 canvas').count(),1)
        p.locator('[onclick="club45()"]').tap()
        p.locator('#p45 canvas').wait_for()
        p.locator('#p45close').tap()
        p.locator('#mode47').tap()
        p.reload()
        p.locator('#mode47[aria-pressed=false]').wait_for()
        self.assertEqual(p.locator('canvas').count(),0)
        self.assertFalse(errors)

    def test_unavailable_graphics_and_navigation(self):
        p, errors = self.open('club', 320, 'reduce')
        p.set_default_timeout(6500)
        p.evaluate("""()=>{const fn=HTMLCanvasElement.prototype.getContext
            HTMLCanvasElement.prototype.getContext=function(k,...args){
             return k.includes('webgl')?null:fn.call(this,k,...args)
            }}""")
        p.locator('#mode47').tap()
        p.locator('#mode47[aria-label*="недоступно"]').wait_for()
        p.locator('[data-a=games47]').tap()
        self.assertEqual(p.locator('.rail9 .on17').inner_text(),'Игры')
        p.locator('[data-a=top47]').tap()
        self.assertEqual(p.locator('.rail9 .on17').inner_text(),'Главная')
        self.assertFalse(errors)
