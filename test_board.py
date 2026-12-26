import unittest
from contextlib import closing
import json
import bank
import business as biz
import joint
import test_joint
from test_business import C


class Council(unittest.TestCase):
    setUp = test_joint.Joint.setUp
    send = test_joint.Joint.send
    act = test_joint.Joint.act
    vote = test_joint.Joint.vote
    proposal = test_joint.Joint.proposal
    invite = test_joint.Joint.invite
    make = test_joint.Joint.make

    def test_exact_thousandth_difference_legacy_and_trade(self):
        with closing(self.connect()) as db,db:
            a = biz.found(db,C,'oil',{'1':500005,'2':499995},self.t)
            old = biz.holders(db,self.ids[0])
            self.assertEqual(biz.card(db,biz.row(db,a),'1')['mine'],50.0005)
            self.assertEqual(biz.card(db,biz.row(db,a),'2')['mine'],49.9995)
            self.assertEqual(sum(biz.split(1003,biz.holders(db,a)).values()),1003)
            biz.schema(db)
            self.assertEqual(biz.holders(db,self.ids[0]),old)
        h = self.make([a,self.ids[0]])
        with closing(self.connect()) as db,db:
            biz.offer(db,C,'1',a,'2',1,0,self.t)
            oid = db.execute('SELECT id FROM biz_offer WHERE biz=?',(a,)).fetchone()[0]
            biz.answer(db,C,'2',oid,True,self.t)
            self.assertEqual(biz.holders(db,a),{'1':490005,'2':509995})
            self.assertEqual(joint.holding(db,a),h)
            self.assertEqual(biz.holders(db,self.ids[0]),old)

    def test_policy_only_moves_own_income(self):
        h = self.make()
        with self.assertRaises(ValueError):
            self.send('3','reinvestPolicy',h=h,rate=40)
        self.send('1','reinvestPolicy',h=h,rate=40)
        with closing(self.connect()) as db,db:
            wallets=lambda: dict(db.execute('SELECT u,safe FROM b11_user WHERE c=?',(C,)))
            before=wallets()
            bid=self.ids[0]
            db.execute('UPDATE biz SET kassa=1000 WHERE id=?',(bid,))
            for _ in range(2):
                biz.collect(db,biz.row(db,bid),self.t)
            self.assertEqual(joint.members(db,C,h),{'1':200,'2':0})
            self.assertEqual(wallets()['1']-before['1'],300)
            self.assertEqual(wallets()['2']-before['2'],500)
        detail=self.act('1','view')['board']['groups'][0]
        self.assertEqual((detail['gross'],detail['saved']),(500,200))

    def test_role_requires_consent(self):
        h=self.make()
        pid=self.proposal('1','boardRole',h=h,role='Финансы')
        self.assertFalse(any(x['role'] for x in self.act('1','view')['board']['groups'][0]['roles']))
        state=self.vote('2',pid)
        self.assertEqual(state['board']['groups'][0]['roles'][0]['role'],'Финансы')

    def test_bid_blocks_creation_and_final_consent(self):
        pid=self.invite()
        with closing(self.connect()) as db,db:
            cid=db.execute('INSERT INTO gov_contract(c,w,scenario,tier,budget,deadline,t) VALUES(?,?,?,?,?,?,?)',
                (C,bank.week(self.t),0,1,20000,self.t+bank.DAY,self.t)).lastrowid
            db.execute('INSERT INTO gov_bid VALUES(?,?,?,?,?,?)',(cid,'u1','1',15000,json.dumps([self.ids[0],None]),self.t))
        with self.assertRaisesRegex(ValueError,'госзаказа'):
            self.vote('1',pid)
        self.vote('1',pid,False)
        with self.assertRaisesRegex(ValueError,'госзаказа'):
            self.invite()
