"""Integration tests for reserve-funded decisions. Temporary SQLite only."""
import unittest
from contextlib import closing
from unittest.mock import patch

import bank
import business as biz
import corp
import joint
import test_business
from test_business import C


class ReservePurchases(unittest.TestCase):
    act = test_business.Business.act
    safe = test_business.Business.safe

    def setUp(self):
        test_business.Business.setUp(self)
        self.seq = 0
        with closing(self.connect()) as db,db:
            db.execute('INSERT INTO economy37(c,started,last_week) VALUES(?,?,?)',(C,self.t,bank.week(self.t)))
            self.ids = [biz.found(db,C,k,{'1':5000,'2':5000},self.t) for k in ('gas','flowers')]
        d = self.send('1','joint',ids=self.ids,name='Маяк',badge='◆')['city']['joint']['decisions'][0]
        self.h = self.send('2','resolve',proposal=d['id'],yes=True)['city']['joint']['groups'][0]['id']
        for u,n in [('1',120000),('2',80000)]:
            self.send(u,'jointIn',h=self.h,n=n)

    def send(self,u,op,**args):
        self.seq += 1
        args.setdefault('requestId',f'corp-purchase-{self.seq}')
        return self.act(u,op,**args)

    def offer(self,kind='store'):
        group, = self.act('1','view')['corp']['groups']
        return next(x for x in group['offers'] if x['kind']==kind)

    def propose(self,kind='store'):
        offer = self.offer(kind)
        parts = {p['id']:p['n'] for p in offer['parts']}
        state = self.send('1','corpBuy',kind=kind,h=self.h,parts=parts)
        return state['corp']['decisions'][0]['id']

    def vote(self,pid,u='2',yes=True,**args):
        return self.send(u,'corpVote',proposal=pid,yes=yes,**args)

    def test_purchase_is_atomic_and_idempotent(self):
        self.assertEqual([(p['n'],p['pct']) for p in self.offer()['parts']],[(63000,60),(42000,40)])
        pid = self.propose()
        with closing(self.connect()) as db,db:
            biz.schema(db)
            fund = bank.fund_total(db,C)
            old = [biz.holders(db,i) for i in self.ids]
            self.assertEqual(joint.members(db,C,self.h),{'1':120000,'2':80000})
            self.assertFalse(biz.live(db,C,'store'))
        self.vote(pid,requestId='corp-first-and-retry')
        self.vote(pid,requestId='corp-first-and-retry')
        self.assertRaises(ValueError,self.vote,pid)
        self.assertEqual((self.safe('1'),self.safe('2')),(380000,420000))
        with closing(self.connect()) as db:
            company, = biz.live(db,C,'store')
            self.assertEqual(joint.holding(db,company['id']),self.h)
            self.assertEqual(joint.members(db,C,self.h),{'1':57000,'2':38000})
            self.assertEqual(bank.fund_total(db,C)-fund,105000)
            self.assertEqual(old,[biz.holders(db,i) for i in self.ids])
            owners = biz.holders(db,company['id'])
            self.assertEqual(owners['1']*2,owners['2']*3)
            self.assertEqual(db.execute('SELECT status,biz FROM corp_purchase').fetchall(),[('done',company['id'])])

    def test_reject_stale_quote_outsider_repeat_vote_and_cross_chat(self):
        self.assertRaises(ValueError,self.send,'1','corpBuy',kind='store',h=self.h,parts={'1':1,'2':104999})
        self.assertRaises(ValueError,self.send,'1','corpBuy',kind='coffee',h=self.h,parts={})
        pid = self.propose()
        self.assertFalse(self.act('3','view')['corp']['decisions'])
        self.assertRaises(ValueError,self.vote,pid,'3')
        self.assertRaises(ValueError,self.vote,pid,'1')
        with closing(self.connect()) as db,db:
            self.assertRaises(ValueError,corp.action,db,-987,'2',
                              dict(op='corpVote',proposal=pid,yes=True,requestId='other-group-01'),self.t)
        self.vote(pid,yes=False)
        self.assertFalse(self.act('1','view')['corp']['decisions'])
        self.assertRaises(ValueError,self.vote,pid)

    def test_expired_or_reversed_contributions_do_not_revive_votes(self):
        pid = self.propose()
        self.send('1','jointOut',h=self.h,n=1)
        self.send('1','jointIn',h=self.h,n=1)
        self.assertRaises(ValueError,self.vote,pid)
        pid = self.propose()
        self.assertRaises(ValueError,self.vote,pid,t=self.t+joint.DURATION)
        self.assertFalse(self.act('2','view',t=self.t+joint.DURATION)['corp']['decisions'])

    def test_purchase_elsewhere_or_pool_blocks_final_vote(self):
        pid = self.propose()
        self.send('3','pool',kind='store',n=15000)
        self.assertRaises(ValueError,self.vote,pid)
        self.vote(pid,yes=False)
        pid = self.propose('taxi')
        self.send('3','buy',kind='taxi')
        self.assertRaises(ValueError,self.vote,pid)
        with closing(self.connect()) as db:
            self.assertEqual(joint.members(db,C,self.h),{'1':120000,'2':80000})

    def test_failed_creation_rolls_back_last_vote_and_contributions(self):
        pid = self.propose()
        with patch.object(biz,'found',side_effect=RuntimeError('test rollback')):
            self.assertRaises(RuntimeError,self.vote,pid)
        with closing(self.connect()) as db:
            self.assertEqual(joint.members(db,C,self.h),{'1':120000,'2':80000})
        self.vote(pid)

    def test_all_members_vote_even_when_only_two_fund(self):
        with closing(self.connect()) as db,db:
            bid = biz.found(db,C,'pizza',{'1':5000,'3':5000},self.t)
        proposal = self.send('1','jointAdd',h=self.h,id=bid)['city']['joint']['decisions'][0]['id']
        for u in '23':
            self.send(u,'resolve',proposal=proposal,yes=True)
        pid = self.propose()
        self.vote(pid)
        self.assertEqual(self.act('3','view')['corp']['decisions'][0]['parts'][2]['n'],0)
        self.vote(pid,'3')
        with closing(self.connect()) as db:
            self.assertNotIn('3',biz.holders(db,biz.live(db,C,'store')[0]['id']))
        self.send('3','jointIn',h=self.h,n=70000)
        offer = self.offer('taxi')
        self.assertEqual((offer['cost'],offer['discount']),(121500,13500))
        self.assertEqual(sum(p['n'] for p in offer['parts']),121500)
        pid = self.propose('taxi')
        self.vote(pid)
        self.vote(pid,'3')
        with closing(self.connect()) as db:
            self.assertEqual(sum(joint.members(db,C,self.h).values()),43500)
            self.assertEqual(len(biz.holders(db,biz.live(db,C,'taxi')[0]['id'])),3)

    def test_allocation_never_exceeds_available_amount(self):
        for a in range(1,35):
            weights = {'1':a,'2':61,'3':77}
            for cost in range(1,sum(weights.values())+1):
                parts = corp._allocate(cost,weights)
                self.assertEqual(sum(parts.values()),cost)
                self.assertTrue(all(0 <= n <= weights[x] for x,n in parts.items()))

    def test_two_parallel_acceptances_spend_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        pid = self.propose()
        ready = Barrier(2)

        def approve(index):
            ready.wait(timeout=5)
            with closing(self.connect()) as db,db:
                db.execute('BEGIN IMMEDIATE')
                try:
                    biz.act(db,C,'2',dict(op='corpVote',proposal=pid,yes=True,
                                          requestId='parallel-corp-'+str(index)),self.t)
                except ValueError as exc:
                    self.assertIn('Голосование закрыто',str(exc))
                    db.rollback()
                    return False
                return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(approve,range(2))),1)
        with closing(self.connect()) as db:
            self.assertEqual(len(biz.live(db,C,'store')),1)
            self.assertEqual(joint.members(db,C,self.h),{'1':57000,'2':38000})

    def test_fractional_stake_matches_quote_and_previous_ownership_unchanged(self):
        # 50,001 / 100,000 corresponds to 50.001%, represented exactly.
        self.send('1','jointOut',h=self.h,n=69999)
        self.send('2','jointOut',h=self.h,n=30001)
        offer = self.offer('wash')
        self.assertEqual([x['pct'] for x in offer['parts']],[50.001,49.999])
        self.vote(self.propose('wash'))
        with closing(self.connect()) as db:
            bid = biz.live(db,C,'wash')[0]['id']
            self.assertEqual(biz.holders(db,bid),{'1':500010,'2':499990})
            self.assertEqual(joint.members(db,C,self.h),{'1':0,'2':0})
            self.assertEqual(biz.holders(db,self.ids[0]),{'1':5000,'2':5000})

    def test_holding_closed_returns_all_contributions_and_voids_vote(self):
        pid = self.propose()
        result = self.send('1','jointClose',h=self.h)
        closing_id = result['city']['joint']['decisions'][0]['id']
        self.send('2','resolve',proposal=closing_id,yes=True)
        self.assertRaises(ValueError,self.vote,pid)
        self.assertEqual((self.safe('1'),self.safe('2')),(500000,500000))
