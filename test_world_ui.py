"""Mobile browser tests using real SQL actions and synthetic local line, no real users or API calls."""
import unittest
from unittest.mock import patch
from contextlib import closing

import arena
import bank
import business
import sport
import test_p30_ui as ui
import test_business as fixtures


class WorldUI(unittest.TestCase):
    setUpClass=classmethod(ui.Responsive.setUpClass.__func__)
    tearDownClass=classmethod(ui.Responsive.tearDownClass.__func__)
    open=ui.Responsive.open

    def setUp(self):
        self.b=fixtures.Business()
        self.b.setUp()
        self.addCleanup(self.b.doCleanups)

    def test_joint_mobile_owners(self):
        import test_joint
        with closing(self.b.connect()) as db,db:
            test_joint.seed(db,self.b.t)

        def screen(owner,width):
            def change(route):
                q=route.request.post_data_json
                with closing(self.b.connect()) as db,db:
                    db.execute('BEGIN IMMEDIATE')
                    out=business.act(db,fixtures.C,owner,q,self.b.t)
                route.fulfill(json=out)
            with patch.dict(ui.FIXTURES['business'],self.b.act(owner,'view')):
                p,errors=self.open('business',width,'reduce')
            p.set_default_timeout(5000)
            p.route('**/business-api',change)
            return p,errors

        p,e=screen('2',390)
        p.locator('[data-go="own"]').click()
        self.assertEqual(p.get_by_role('button',name='Управлять',exact=True).count(),3)
        p.locator('#biz22_3').get_by_role('button',name='Управлять',exact=True).click()
        self.assertIn('49,99%',p.locator('#dlg .rights38').inner_text())
        p.locator('#brand36').fill('Заправка')
        p.get_by_role('button',name='Сохранить настройки').click()
        p.locator('#biz22_3 h3').filter(has_text='Заправка').wait_for()
        p.locator('#biz22_1 .jointLink38').click()
        p.get_by_role('button',name='Создать совместный холдинг').click()
        p.locator('#jointName38').fill('Север и Юг')
        p.locator('[data-firm="2"]').click()
        p.locator('[data-firm="3"]').click()
        self.assertTrue(p.locator('#submit38').is_disabled())
        p.locator('[data-firm="2"]').click()
        p.locator('[data-firm="3"]').click()
        p.get_by_role('button',name='Пригласить партнёров').click()
        p.locator('[data-proposal]').wait_for()
        other,ee=screen('1',320)
        other.locator('[data-go="group"]').click()
        other.get_by_role('button',name='Вступить').click()
        other.locator('[data-joint]').wait_for()
        p.get_by_role('button',name='Обновить решения').click()
        p.locator('[data-joint]').wait_for()
        for page in [p,other]:
            self.assertEqual(page.locator('[data-joint] button.firm38').count(),3)
            self.assertIn('Север и Юг',page.locator('[data-joint]').inner_text())
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"))
        p.locator('[data-joint]').get_by_text('Доли по компаниям').click()
        self.assertIn('50,01%',p.locator('[data-joint] details[open]').inner_text())
        p.locator('[data-joint] button.firm38').last.click()
        self.assertEqual(p.locator('#brand36').input_value(),'Заправка')
        self.assertFalse(e+ee)

    def test_joint_add_and_remove_company(self):
        import test_joint
        with closing(self.b.connect()) as db,db:
            ids=test_joint.seed(db,self.b.t)
            h=db.execute("INSERT INTO joint38(c,name,badge) VALUES(?,'Север','◆')",(fixtures.C,)).lastrowid
            db.executemany('INSERT INTO joint_firm38 VALUES(?,?)',[(i,h) for i in ids[:2]])
            db.executemany('INSERT INTO joint_member38(h,u) VALUES(?,?)',[(h,'1'),(h,'2')])
            pizza=business.found(db,fixtures.C,'pizza',{'2':6000,'3':4000},self.b.t)
        def change(route):
            q=route.request.post_data_json
            with closing(self.b.connect()) as db,db:
                db.execute('BEGIN IMMEDIATE')
                out=business.act(db,fixtures.C,'2',q,self.b.t)
            route.fulfill(json=out)
        with patch.dict(ui.FIXTURES['business'],self.b.act('2','view')):
            p,e=self.open('business',360,'reduce')
        p.set_default_timeout(5000)
        p.route('**/business-api',change)
        p.locator('[data-go="group"]').click()
        p.locator('[data-joint]').get_by_text('Совместные решения').click()
        p.get_by_role('button',name='Добавить компанию').click()
        self.assertEqual(p.locator('#dlg button.firm38').count(),2)   # gas and the new pizzeria, both outside holdings
        p.locator('#dlg button.firm38').filter(has_text='№%d'%pizza).click()
        p.locator('[data-proposal]').filter(has_text='Добавить компанию').wait_for()
        p.locator('[data-joint]').get_by_text('Совместные решения').click()
        self.assertTrue(p.get_by_role('button',name='Вывести компанию').is_disabled())   # one decision at a time
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth <= innerWidth+1"))
        p.screenshot(path=__import__('os').environ.get('SHOT','/dev/null'),full_page=True) if __import__('os').environ.get('SHOT') else None
        self.assertFalse(e)

    def test_mobile_city(self):
        v=self.b.act('1','buy',kind='coffee')
        v=self.b.act('1','buy',kind='kiosk')
        def change(route):
            q=route.request.post_data_json
            with closing(self.b.connect()) as db,db:
                route.fulfill(json=business.act(db,fixtures.C,'1',q,self.b.t))
        for width in (320,390,430):
            with patch.dict(ui.FIXTURES['business'],v):
                p,e=self.open('business',width,'reduce')
            p.set_default_timeout(4500)
            p.route('**/business-api',change)
            self.assertEqual(p.locator('.pin36').count(),26)
            p.locator('[data-go="own"]').click()
            p.get_by_role('button',name='Управлять',exact=True).first.click()
            p.locator('#brand36').fill('Лавка '+str(width))
            p.locator('#tariff36').select_option('high')
            p.get_by_role('button',name='Сохранить настройки').click()
            p.locator('#biz22_1 h3').first.filter(has_text='Лавка '+str(width)).wait_for()
            p.locator('[data-go="shop"]').click()
            p.get_by_role('button',name='По бюджету').click()
            self.assertLess(p.locator('#catalog35 .card').count(),26)
            p.locator('[data-go="group"]').click()
            p.get_by_role('button',name='Создать холдинг').wait_for()
            self.assertLessEqual(p.evaluate('document.documentElement.scrollWidth'),width+1)
            self.assertFalse(e)
            p.close()

    def test_cup_field_and_calculator(self):
        t=bank.week(self.b.t)+7200
        feed=sport.Feed()
        for i in range(1,6):
            feed.events[i]=dict(id=i,t=t+i*3600,s='NotStarted',h='Арсенал',a='Ливерпуль',
                l=39,seen=t,o={8250:1.75,8253:4,8256:3},score=[None,None],sec=0)
        data=dict(line=list(feed.events.values()),leagues={39:'АПЛ'},lineSeen=t,t=t,
            markets={m:['1X2',sport.MARKETS[m][3]] for m in (8250,8253,8256)})
        def handler(route):
            q=route.request.post_data_json
            with closing(self.b.connect()) as db,db:
                sport.member(db,fixtures.C,'1','Тест')
                if 'arena' in q:
                    out=arena.contest(db,fixtures.C,'1',q,t)
                elif 'match' in q:
                    out=dict(match=feed.events[q['match']],mine=[],events=[],dm=[])
                else:
                    out={**ui.FIXTURES['sport'],**data}
            route.fulfill(json=out)
        with patch.object(sport,'feed',feed),patch.dict(ui.FIXTURES['sport'],data):
            p,e=self.open('sport',320,'reduce')
            p.set_default_timeout(5000)
            p.route('**/sport-api',handler)
            p.locator('.feature36').click()
            p.locator('.field36 svg').wait_for()
            p.locator('[data-a="close"]').click()
            p.locator('#screen11 [data-a="cup"]').click()
            p.locator('.score36 input').first.wait_for()
            for field in p.locator('.score36 input').all():
                field.fill('1')
            p.locator('[data-a="submit36"]').click()
            p.get_by_text('Обновить прогнозы',exact=True).wait_for()
            p.locator('[data-a="close"]').click()
            for i in range(1,5):
                p.locator('[data-a="pick:'+str(i)+':8250"]').click()
            p.locator('#ticket button').click()
            p.locator('#type').select_option('3')
            p.locator('#leg22_0').select_option('-1')
            self.assertIn('С выплатой 1 из 4',p.locator('#scenario22').inner_text())
            self.assertLessEqual(p.evaluate('document.documentElement.scrollWidth'),321)
            self.assertFalse(e)
            p.close()
