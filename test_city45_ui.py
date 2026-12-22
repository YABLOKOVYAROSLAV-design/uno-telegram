"""Render the production modules from local assets. No credentials or external sites."""
from unittest.mock import patch
import unittest
import time

import test_p30_ui as ui
import test_joint
import test_business


class SceneUI(unittest.TestCase):
    setUpClass = classmethod(ui.Responsive.setUpClass.__func__)
    tearDownClass = classmethod(ui.Responsive.tearDownClass.__func__)
    open = ui.Responsive.open

    def check_scene(self,p,title):
        p.set_default_timeout(12000)
        p.locator('#p45 canvas').wait_for()
        p.locator('#p45 .p45caption').filter(has_text=title).wait_for()
        self.assertEqual(p.locator('#p45 canvas').count(),1)
        self.assertTrue(p.evaluate("document.getElementById('p45').scrollWidth<=innerWidth+1"))
        self.assertTrue(p.locator('#p45 canvas').evaluate('el=>el.width>0 && el.height>0'))

    def tap(self,p,key):
        p.locator('#p45 :is(.p45rail,.p45panel,.p45tools,.p45cam) [data-do="'+key+'"]').first.click()

    def test_city_owners_and_council(self):
        g=test_joint.Joint()
        self.addCleanup(g.doCleanups)
        g.setUp()
        h=g.make()
        with patch.dict(ui.FIXTURES['business'],g.act('1','view')):
            p,e=self.open('business',320,'reduce')
        p.locator('.portal45').first.click()
        self.check_scene(p,'Город клуба')
        self.assertEqual(p.locator('#p45 .p45rail [data-do^=z]').count(),7)
        for key in ('z0','z2','z4','map','own','tower','h'+str(h)):
            self.tap(p,key)
        self.check_scene(p,'Маяк')
        self.tap(p,'council')
        self.check_scene(p,'Маяк')
        p.locator('#p45 .p45panel').filter(has_text='Совет').wait_for()
        self.tap(p,'hq')
        p.locator('#p45 .p45panel').filter(has_text='Итог недели').wait_for()
        self.tap(p,'style')
        p.locator('#style45').wait_for()
        self.assertEqual(p.locator('#p45').count(),0)
        self.assertFalse(e)

    def test_club_and_free_spin(self):
        p,e=self.open('club',390,'reduce')
        p.locator('[onclick="club45()"]').click()
        self.check_scene(p,'Турнир дня')
        self.tap(p,'poker')
        self.check_scene(p,'Покер')
        self.tap(p,'casino')
        self.check_scene(p,'Казино')
        calls=[]
        p.on('request',lambda r:calls.append(r.url) if '/bank-api' in r.url else None)
        self.tap(p,'spin')
        p.locator('#p45 .p45panel').filter(has_text='Рулетка без ставок ·').wait_for()
        self.assertFalse(calls)
        p.locator('#p45close').click()
        self.assertFalse(e)

    def test_stadium_real_event_and_viewpoint(self):
        p,e=self.open('sport',360,'reduce')
        p.evaluate("""()=>{snapshot9={match:{id:123,h:'Север',a:'Юг',score:[2,1],sec:3900,s:'Live'},
            players:[{teamId:1,startXI:true,grid:'1:1'}],teams:[{id:1}],events:[
            {name:'Yellow Card',elapsed:50,player:{name:'Тест'}}]};stadium45()}""")
        self.check_scene(p,'Север 2 : 1 Юг')
        self.tap(p,'vip')
        self.tap(p,'tactics')
        self.assertIn('Жёлтая',p.locator('.p45panel').inner_text())
        p.evaluate('snapshot9.match.score=[2,2]')
        self.check_scene(p,'Север 2 : 2 Юг')
        p.locator('#p45close').click()
        self.assertFalse(e)

    def test_market_navigation(self):
        ts=int(time.time())
        data=dict(catalog={'TEST':['Тест','crypto','USD',1,1800000,2000000,ts,0,10,'crypto','Kraken',ts,True]},
                  bars=[],history=[],fx=['100','22.12.2026'])
        with patch.dict(ui.FIXTURES['stocks'],data):
            p,e=self.open('stocks',430,'reduce')
            p.locator('.portal45').first.click()
            self.check_scene(p,'Биржевой зал')
            self.tap(p,'stock0')
            self.assertIn('Kraken',p.locator('#dQuote').inner_text())
            self.assertFalse(e)

    def test_webgl_unavailable_leaves_navigation(self):
        p,e=self.open('club',320,'reduce')
        p.evaluate("""()=>{const context=HTMLCanvasElement.prototype.getContext
            HTMLCanvasElement.prototype.getContext=function(k,...args){
             return k.includes('webgl')?null:context.call(this,k,...args)
            }}""")
        p.locator('[onclick="club45()"]').click()
        p.get_by_text('3D недоступно').wait_for(timeout=9000)
        p.locator('#p45close').click()
        self.assertEqual(p.locator('.home17 .tile').count(),7)
        self.assertFalse(e)

    def test_adaptive_or_manual_resolution(self):
        g=test_joint.Joint()
        self.addCleanup(g.doCleanups)
        g.setUp()
        with patch.dict(ui.FIXTURES['business'],g.act('1','view')):
            p,e=self.open('business',320,'reduce')
        p.locator('.portal45').first.tap()
        self.check_scene(p,'Город клуба')
        quality=p.locator('#p45 [data-quality]')
        self.assertEqual(quality.input_value(),'auto')
        p.locator('#p45 .fps46').tap()
        self.assertEqual(p.locator('#p45 .fps46').inner_text(),'Без анимации')
        quality.select_option('0')
        self.check_scene(p,'Город клуба')
        self.assertEqual(quality.input_value(),'0')
        self.assertTrue(p.evaluate("""()=>{
            const bounds=k=>document.querySelector(k).getBoundingClientRect()
            return bounds('.fps46').right<=bounds('.p45cam').left
        }"""))
        p.locator('#p45close').tap()
        p.locator('.portal45').first.tap()
        self.check_scene(p,'Город клуба')
        self.assertEqual(quality.input_value(),'0')
        self.assertFalse(e)
