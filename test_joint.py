"""Co-owners, independent reserves, consent, transfers and retries on a local database."""
from contextlib import closing
import json
import unittest
from time import time_ns

import bank
import business as biz
import city
import joint
import test_business
from test_business import C


def seed(db,t):
    db.execute('INSERT INTO economy37(c,started,last_week) VALUES(?,?,?)',(C,t,bank.week(t)))
    return [biz.found(db,C,k,{'1':10000-bp,'2':bp},t)
            for k,bp in [('kiosk',5000),('flowers',5000),('gas',4999)]]


class Joint(unittest.TestCase):
    act=test_business.Business.act
    safe=test_business.Business.safe

    def setUp(self):
        test_business.Business.setUp(self)
        with closing(self.connect()) as db,db:
            self.ids=seed(db,self.t)

    def send(self,u,op,**kw):
        kw.setdefault('requestId',str(time_ns()))
        return self.act(u,op,**kw)

    def vote(self,u,pid,yes=True,**kw):
        return self.send(u,'resolve',proposal=pid,yes=yes,**kw)

    def proposal(self,u,op,**kw):
        result=self.send(u,op,**kw)['city']['joint']['decisions']
        return next(x['id'] for x in result if x['op']==op)

    def invite(self,ids=None):
        return self.proposal('2','joint',ids=ids or self.ids,name='Маяк',badge='◆')

    def make(self,ids=None):
        pid=self.invite(ids)
        return self.vote('1',pid)['city']['joint']['groups'][0]['id']

    def status(self,u):
        return self.act(u,'view')['city']['joint']

    def test_equal_and_unequal_access_without_holding(self):
        for who in ('1','2'):
            cards=self.act(who,'view')['mine']
            self.assertTrue(all(b['canManage'] for b in cards))
            if who=='2':self.assertEqual([b['mine'] for b in cards],[50,50,49.99])
            for i in self.ids:
                opts=dict(id=i,name='Вывеска '+who,zone=1,tariff='normal')
                out=self.send(who,'configure',**opts)
                self.assertEqual(next(x for x in out['mine'] if x['id']==i)['plan']['brand'],opts['name'])
                self.assertRaises(ValueError,self.send,'3','configure',**opts)
        self.send('2','train',id=self.ids[0],level=0,cost=1500)
        self.send('2','branch',id=self.ids[0],zone=2,n=5000)
        self.assertEqual((self.safe('1'),self.safe('2')),(500000,493500))
        with closing(self.connect()) as db,db:
            other=biz.found(db,C,'taxi',{'1':9999,'2':1},self.t)
        with self.assertRaisesRegex(ValueError,'25%'):    # 0.01% no longer manages the district and brand
            self.send('2','configure',id=other,name='Такси',zone=3,tariff='normal')
        self.send('1','configure',id=other,name='Такси',zone=3,tariff='normal')
        self.assertTrue(self.make([other,self.ids[0]]))

    def test_joint_approval_and_restart(self):
        pid=self.invite()
        self.assertFalse(self.status('2')['groups'])
        self.assertTrue(self.status('2')['decisions'][0]['agreed'])
        self.assertFalse(self.status('1')['decisions'][0]['agreed'])
        self.assertFalse(self.status('3')['decisions'])
        self.assertRaises(ValueError,self.vote,'2',pid)
        self.assertRaises(ValueError,self.vote,'3',pid)
        self.assertRaises(ValueError,self.invite)
        self.vote('1',pid,requestId='approve-idempotent')
        self.vote('1',pid,requestId='approve-idempotent')
        with closing(self.connect()) as db,db:
            biz.schema(db)
            self.assertEqual(biz.holders(db,self.ids[-1]),{'1':5001,'2':4999})
            self.assertEqual(city.controlled(db,C,'1'),[])
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchall(),[('ok',)])
        for u in '12':
            group,=self.status(u)['groups']
            self.assertEqual([x['id'] for x in group['companies']],self.ids)
            self.assertEqual(group['name'],'Маяк')
            self.assertEqual(group['balance'],0)
            self.assertEqual(self.safe(u),500000)
        self.assertFalse(self.status('3')['groups'])
        self.assertRaises(ValueError,self.invite)

    def test_decline_expiry_and_cross_chat(self):
        for ids in (self.ids[:1],self.ids[:1]*2,[1,True],[1,971],['1','2']):
            self.assertRaises(ValueError,self.invite,ids)
        self.assertRaises(ValueError,self.send,'3','joint',ids=self.ids,name='X',badge='◆')
        pid=self.invite()
        with closing(self.connect()) as db,db:
            self.assertRaises(ValueError,joint.resolve,db,-555,'1',dict(proposal=pid,yes=True),self.t)
        self.vote('1',pid,False)
        self.assertFalse(self.status('2')['decisions'])
        pid=self.invite()
        self.assertRaises(ValueError,self.vote,'1',pid,t=self.t+joint.DURATION)
        self.vote('2',pid,False)
        self.assertRaises(ValueError,self.act,'2','joint',ids=self.ids,name='X',badge='◆')

    def test_reserve_and_sponsor(self):
        h=self.make()
        for u,n in [('1',12000),('2',48000)]:
            v=self.act(u,'view')
            for _ in range(2):
                k=self.send(u,'jointIn',h=h,n=n,requestId='duplicate-money')
            self.assertEqual(v['assets']+v['wallet'],k['assets']+k['wallet'])
        self.assertRaises(ValueError,self.send,'1','jointOut',h=h,n=12001)
        self.assertRaises(ValueError,self.send,'3','jointIn',h=h,n=5000)
        self.assertRaises(ValueError,self.send,'2','jointOut',h=h,n=-2)
        pid=self.proposal('1','jointSponsor',h=h)
        self.send('1','jointOut',h=h,n=1)
        self.assertRaises(ValueError,self.vote,'2',pid)
        self.send('1','jointIn',h=h,n=1)
        pid=self.proposal('2','jointSponsor',h=h)
        self.vote('1',pid)
        self.assertRaises(ValueError,self.send,'1','jointSponsor',h=h)
        self.assertEqual([self.status(u)['groups'][0]['own'] for u in '12'],[2000,8000])
        with closing(self.connect()) as db:
            self.assertEqual(city.sponsors(db,C,self.t),['◆ Маяк'])
            self.assertEqual(city.capital(db,C,'1'),2000)
            self.assertEqual(city.capital(db,C,'2'),8000)
        self.assertEqual(self.status('1')['groups'][0]['balance'],10000)

    def test_upgrades_services_sales_unanimous(self):
        bid=self.ids[0]
        self.assertRaises(ValueError,self.act,'1','sell',id=bid)
        pid=self.proposal('2','upgrade',id=bid,approved=True)
        self.assertEqual((self.safe('1'),self.safe('2')),(500000,500000))
        self.assertRaises(ValueError,self.vote,'3',pid)
        self.vote('1',pid)
        self.assertEqual((self.safe('1'),self.safe('2')),(497750,497750))
        self.assertRaises(ValueError,self.vote,'1',pid)
        pid=self.proposal('1','service',id=bid,kind='cover',on=True)
        self.assertFalse(self.act('2','view')['mine'][0]['services'])
        self.vote('2',pid)
        self.assertEqual(self.act('2','view')['mine'][0]['services'],['cover'])
        pid=self.proposal('1','sell',id=bid)
        self.vote('2',pid,False)
        self.assertEqual(len(self.act('1','view')['mine']),3)
        pid=self.proposal('2','sell',id=bid)
        self.vote('1',pid)
        self.assertEqual(len(self.act('1','view')['mine']),2)
        self.assertEqual((self.safe('1'),self.safe('2')),(505550,505550))

    def test_funds_failure_rolls_back_final_consent(self):
        with closing(self.connect()) as db,db:
            db.execute("UPDATE b11_user SET safe=1 WHERE u='1'")
        pid=self.proposal('2','upgrade',id=self.ids[-1])
        self.assertRaises(ValueError,self.vote,'1',pid)
        self.assertEqual(self.safe('2'),500000)
        self.assertFalse(self.status('1')['decisions'][0]['agreed'])
        self.assertEqual(self.act('2','view')['mine'][-1]['level'],1)

    def transfer(self,bid,to):
        offer=self.act('1','offer',id=bid,to=to,pct=1,price=0)['offers'][0]['id']
        self.act(to,'accept',offer=offer)

    def test_transfer_invalidates_stale_consent_and_refunds(self):
        bid=self.ids[0]
        p=self.invite()
        self.transfer(bid,'2')
        self.assertRaises(ValueError,self.vote,'1',p)
        h=self.make(self.ids[:2])
        self.send('2','jointIn',h=h,n=4153)
        p=self.proposal('1','sell',id=bid)
        self.transfer(bid,'2')
        self.assertRaises(ValueError,self.vote,'2',p)
        self.assertEqual(self.status('2')['groups'][0]['own'],4153)
        self.transfer(bid,'3')
        self.assertFalse(self.status('2')['groups'])
        self.assertEqual(self.safe('2'),500000)
        self.assertRaises(ValueError,self.send,'2','jointOut',h=h,n=4153)

    def test_stale_screen_and_tariff_votes(self):
        bid=self.ids[0]
        self.send('2','vote',id=bid,tariff='high')
        with closing(self.connect()) as db:
            shares={str(i):biz.holders(db,i) for i in self.ids}
        self.transfer(bid,'2')
        self.assertRaises(ValueError,self.send,'2','joint',ids=self.ids,shares=shares,name='X',badge='◆')
        self.assertRaises(ValueError,self.send,'2','upgrade',id=bid,level=1,myBp=5000)
        self.assertRaises(ValueError,self.send,'2','upgrade',id=bid,level=2,myBp=5100)
        self.assertFalse(self.status('1')['decisions'])
        self.assertFalse(self.act('1','view')['mine'][0]['vote'])
        self.assertTrue(self.make())

    def test_supply_charged_to_initiator_only_after_acceptance(self):
        with closing(self.connect()) as db,db:
            seller=biz.found(db,C,'oil',{'3':10000},self.t)
        self.send('3','configure',id=seller,name='Нефть',zone=3,tariff='normal',ask=50000)   # oil: the 50 000 ₽ ceiling is also the minimum
        pid=self.proposal('2','supply',id=self.ids[-1],seller=seller,n=50000)
        self.assertEqual(self.safe('2'),500000)
        self.vote('1',pid)
        self.assertEqual((self.safe('1'),self.safe('2')),(500000,450000))
        self.assertEqual(self.act('3','view')['mine'][0]['kassa'],50000)

    def test_no_supply_between_firms_with_a_common_owner(self):
        with closing(self.connect()) as db,db:
            seller=biz.found(db,C,'oil',{'2':100,'3':9900},self.t)
        self.send('3','configure',id=seller,name='Нефть',zone=3,tariff='normal',ask=50000)
        with self.assertRaisesRegex(ValueError,'самому себе'):
            self.send('2','supply',id=self.ids[-1],seller=seller,n=50000)

    def test_three_partners_across_firms(self):
        self.transfer(self.ids[-1],'3')
        pid=self.invite()
        self.vote('1',pid)
        self.assertFalse(self.status('1')['groups'])
        self.vote('3',pid)
        g=self.status('3')['groups'][0]
        self.assertEqual(len(g['members']),3)
        self.assertRaises(ValueError,self.send,'3','configure',id=self.ids[0],name='X',zone=0,tariff='normal')
        self.send('3','jointIn',h=g['id'],n=49999)
        pid=self.proposal('3','jointClose',h=g['id'])
        self.vote('2',pid)
        self.vote('1',pid)
        self.assertEqual(self.safe('3'),500000)
        self.assertFalse(self.status('1')['groups'])

    def test_add_and_remove_company(self):
        h=self.make(self.ids[:2])
        with closing(self.connect()) as db,db:
            pizza=biz.found(db,C,'pizza',{'2':6000,'3':4000},self.t)
        self.assertRaises(ValueError,self.send,'3','jointAdd',h=h,id=pizza)           # not a member
        self.assertRaises(ValueError,self.send,'1','jointAdd',h=h,id=pizza)           # not an owner of the company
        pid=self.proposal('2','jointAdd',h=h,id=pizza)
        self.assertEqual({v['name'] for v in self.status('3')['decisions'][0]['voters']}, {v['name'] for v in self.status('1')['decisions'][0]['voters']})
        self.vote('1',pid)
        self.assertEqual(len(self.status('1')['groups'][0]['companies']),2)
        self.vote('3',pid)
        g=self.status('3')['groups'][0]
        self.assertEqual(([b['id'] for b in g['companies']],len(g['members'])),(self.ids[:2]+[pizza],3))
        self.assertRaises(ValueError,self.send,'2','jointAdd',h=h,id=pizza)           # already in
        self.send('3','jointIn',h=h,n=1000)
        pid=self.proposal('1','jointRemove',h=h,id=pizza)
        self.vote('2',pid)
        self.vote('3',pid)
        g=self.status('1')['groups'][0]
        self.assertEqual(([b['id'] for b in g['companies']],len(g['members'])),(self.ids[:2],2))
        self.assertFalse(self.status('3')['groups'])
        self.assertEqual(self.safe('3'),500000)                                         # reserve returned
        pid=self.proposal('1','jointRemove',h=h,id=self.ids[1])
        self.vote('2',pid)
        self.assertFalse(self.status('1')['groups'])                                    # one company left: closed

    def test_company_in_open_gov_bid_stays_put(self):
        h=self.make(self.ids[:2])
        with closing(self.connect()) as db,db:
            biz.schema(db)
            w=bank.week(self.t)
            cid=db.execute('INSERT INTO gov_contract(c,w,scenario,tier,budget,deadline,t) VALUES(?,?,?,?,?,?,?)',(C,w,0,1,20000,self.t+bank.DAY,self.t)).lastrowid
            db.execute('INSERT INTO gov_bid VALUES(?,?,?,?,?,?)',(cid,'h%d'%h,'1',15000,json.dumps([self.ids[0],None]),self.t))
            db.execute('INSERT INTO gov_bid VALUES(?,?,?,?,?,?)',(cid,'u1',' 1',15000,json.dumps([None,self.ids[2]]),self.t))
        with self.assertRaisesRegex(ValueError,'госзаказа'):
            self.send('1','jointRemove',h=h,id=self.ids[0])
        with self.assertRaisesRegex(ValueError,'госзаказа'):
            self.send('1','jointAdd',h=h,id=self.ids[2])
