"""Offline WebGL and accessible HTML checks, with synthetic page data only."""
import unittest
from unittest.mock import patch

import test_p30_ui as ui
import test_city45_ui as scenes
import test_joint


class Worlds(unittest.TestCase):
    setUpClass = classmethod(ui.Responsive.setUpClass.__func__)
    tearDownClass = classmethod(ui.Responsive.tearDownClass.__func__)
    open = ui.Responsive.open
    tap = scenes.SceneUI.tap
    check_scene = scenes.SceneUI.check_scene

    def test_company_and_holding(self):
        club = test_joint.Joint()
        self.addCleanup(club.doCleanups)
        club.setUp()
        club.make()
        with patch.dict(ui.FIXTURES['business'], club.act('1', 'view')):
            p, errors = self.open('business', 320, 'reduce')
        p.locator('[data-go="own"]').click()
        p.get_by_text('Макет 3D', exact=True).first.tap()
        self.check_scene(p, p.evaluate('S.mine[0].plan.brand||S.mine[0].name'))
        self.tap(p, 'cash')
        self.tap(p, 'earlier')
        self.assertIn(p.evaluate('S.mine[0].chart.at(-2)[0]'), p.locator('.p45panel').inner_text())
        self.tap(p, 'report')
        p.locator('.daily47 input').press('Home')
        self.assertIn(p.evaluate('S.mine[0].chart[0][0]'), p.locator('.daily47 output').inner_text())
        p.evaluate('closeSheet()')
        p.locator('[data-go="group"]').click()
        p.get_by_text('Кабинет 3D', exact=True).first.tap()
        self.check_scene(p, 'Маяк')
        self.tap(p, 'firms')
        self.tap(p, 'firm1')
        self.assertIn(p.evaluate('S.city.joint.groups[0].companies[1].name'), p.locator('.p45panel').inner_text())
        self.tap(p, 'board')
        p.locator('.p45panel').filter(has_text='Совет').wait_for()
        p.locator('#p45close').tap()
        self.assertFalse(errors)

    def test_chart_cursor_and_candles(self):
        now = ui.NOW
        data = dict(catalog={'DEMO':['Тест','ru','RUB',1,22000000,21000000,now,0,10,'share','Тест',now,False]},
                    bars=[[now-3600,17,20,15,19,130],[now,19,23,17,22,120]],history=[])
        with patch.dict(ui.FIXTURES['stocks'], data):
            p, errors = self.open('stocks', 320, 'reduce')
            p.locator('.portal45').first.tap()
            self.check_scene(p, 'Биржевой зал')
            self.tap(p, 'stock0')
            p.locator('#volume47').wait_for()
        p.locator('#chart').press('Home')
        self.assertIn('Закр. 19', p.locator('#read22').inner_text())
        p.locator('#chart').press('ArrowRight')
        self.assertIn('Закр. 22', p.locator('#read22').inner_text())
        p.locator('#volume47').tap()
        self.check_scene(p, 'DEMO')
        self.tap(p, 'closeup')
        self.tap(p, 'prev')
        self.assertIn('закрытие 19', p.locator('.p45panel').inner_text())
        self.tap(p, 'return')
        self.assertEqual(p.locator('#p45').count(), 0)
        self.assertTrue(p.locator('#dlg').is_visible())
        self.assertFalse(errors)

    def test_event_history_and_hall(self):
        top = dict(id='sample', q='Тест <вопрос>', prices=[.61,.39], outcomes=['Да','Нет'], status='open',
                   odds=[1.54,2.4], history=[[100,.42],[130,.32],[500,.61]], cat='sample', top=1, vol=1000, move=.03)
        own = dict(id=19,q='Матч группы',options=['П1','П2'],pool=[15,45],status='open',ends=ui.NOW,
                   bets=[],vote=False,author='2',aname='Тест')
        with patch.dict(ui.FIXTURES['markets'],top=[top],own=[own]):
            p, errors = self.open('markets', 320, 'reduce')
        p.locator('.forecast47 summary').tap()
        p.locator('.forecast47 input').press('ArrowLeft')
        self.assertIn('32%', p.locator('.forecast47 output').inner_text())
        p.locator('.forecast47 svg').tap(position={'x':4, 'y':50})
        self.assertIn('42%', p.locator('.forecast47 output').inner_text())
        calls = []
        p.on('request', lambda r: calls.append(r.url) if r.method == 'POST' else None)
        p.locator('[data-a=hall47]').tap()
        self.check_scene(p, 'Зал событий')
        self.assertIn('61%', p.locator('.p45panel').inner_text())
        self.tap(p, 'local')
        self.assertIn('Банк 60', p.locator('.p45panel').inner_text())
        self.tap(p, 'open')
        self.assertTrue(p.locator('[data-event47="19"]').is_visible())
        self.assertFalse(p.locator('#sheet').is_visible())
        self.assertFalse(calls)
        self.assertFalse(errors)

    def test_stadium_score_and_cup(self):
        p, errors = self.open('sport', 360, 'reduce')
        p.evaluate("""()=>{snapshot9={match:{id:123,h:'Север',a:'Юг',score:[2,1],sec:3900,s:'Live'},
            players:[],teams:[],round:'Финал',events:[],stats:{totalShotsHome:9,totalShotsAway:4}};stadium45()}""")
        self.check_scene(p, 'Север 2 : 1 Юг')
        self.tap(p, 'score')
        self.assertIn('Удары 9 / 4', p.locator('.p45panel').inner_text())
        p.evaluate('snapshot9.match.score=[2,2]')
        self.check_scene(p, 'Север 2 : 2 Юг')
        self.tap(p, 'wide')
        p.locator('#p45close').tap()
        p.evaluate("""()=>{document.querySelector('#main').innerHTML=ranking47({
            u:1,players:[{id:1,name:'Я',total:7},{id:2,name:'Друг',total:2}]})}""")
        self.assertIn('7 оч.', p.locator('.ranking47 [aria-current]').inner_text())
        self.assertFalse(errors)
