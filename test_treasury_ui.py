"""Two mobile sessions, local business API and isolated SQLite database."""
from contextlib import closing
import unittest
from unittest.mock import patch

import business
import joint
import test_business
import test_joint
import test_world_ui as world


class TreasuryUI(unittest.TestCase):
    setUpClass = classmethod(world.WorldUI.setUpClass.__func__)
    tearDownClass = classmethod(world.WorldUI.tearDownClass.__func__)
    setUp = world.WorldUI.setUp
    open = world.WorldUI.open

    def screen(self, owner, width):
        def change(route):
            with closing(self.b.connect()) as db,db:
                db.execute('BEGIN IMMEDIATE')
                out = business.act(db,test_business.C,owner,route.request.post_data_json,self.b.t)
            route.fulfill(json=out)

        with patch.dict(world.ui.FIXTURES['business'],self.b.act(owner,'view')):
            page, errors = self.open('business',width,'reduce')
        page.set_default_timeout(5000)
        page.route('**/business-api',change)
        page.locator('[data-go="group"]').click()
        return page, errors

    def test_mobile_offer_and_unanimous_purchase(self):
        c = test_business.C
        with closing(self.b.connect()) as db,db:
            ids = test_joint.seed(db,self.b.t)
            h = db.execute("INSERT INTO joint38(c,name,badge) VALUES(?,'Север','◆')",(c,)).lastrowid
            db.executemany('INSERT INTO joint_firm38 VALUES(?,?)',[(i,h) for i in ids])
            db.executemany('INSERT INTO joint_member38(h,u) VALUES(?,?)',[(h,'1'),(h,'2')])
        for owner,n in [('1',50001),('2',49999)]:
            self.b.act(owner,'jointIn',h=h,n=n,requestId='seed-for-treasury-'+owner)
        first,e1 = self.screen('1',320)
        first.locator('[data-treasury]').click()
        first.locator('[data-offer="wash"]').click()
        self.assertIn('50,001%',first.locator('[data-corp-terms]').inner_text())
        self.assertTrue(first.evaluate('document.querySelector("#dlg").scrollWidth <= innerWidth'))
        first.get_by_role('button',name='Предложить покупку').click()
        first.locator('[data-treasury-vote]').wait_for()
        with closing(self.b.connect()) as db:
            self.assertFalse(business.live(db,c,'wash'))
            self.assertEqual(sum(joint.members(db,c,h).values()),100000)
        second,e2 = self.screen('2',390)
        second.get_by_role('button',name='Условия покупки').click()
        self.assertIn('49,999%',second.locator('[data-corp-terms]').inner_text())
        second.get_by_role('button',name='Одобрить покупку').click()
        second.locator('[data-treasury-vote]').wait_for(state='detached')
        with closing(self.b.connect()) as db:
            wash, = business.live(db,c,'wash')
            self.assertEqual(joint.holding(db,wash['id']),h)
            self.assertEqual(business.holders(db,wash['id']),{'1':500010,'2':499990})
            self.assertEqual(joint.members(db,c,h),{'1':0,'2':0})
        for page in [first,second]:
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'))
        self.assertFalse(e1+e2)
