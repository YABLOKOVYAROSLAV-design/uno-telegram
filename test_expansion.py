import sqlite3
import unittest

import joint
import expansion


class Intent(unittest.TestCase):
    def setUp(self):
        self.db=db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        joint.schema(db)
        expansion.schema(db)
        expansion.schema(db)
        db.execute('CREATE TABLE biz_ownership (biz INTEGER,u TEXT,bp INTEGER,seq INTEGER PRIMARY KEY)')
        for h,c,people in [(1,-1,'12'),(2,-1,'23'),(3,-2,'34')]:
            db.execute('INSERT INTO joint38(id,c,name) VALUES(?,?,?)',(h,c,str(h)))
            db.execute('INSERT INTO joint_firm38 VALUES(?,?)',(h,h))
            for person in people:
                db.execute('INSERT INTO joint_member38 VALUES(?,?,45)',(h,person))
                db.execute('INSERT INTO biz_ownership(biz,u,bp) VALUES(?,?,5000)',(h,person))
        self.q=dict(op='expandPlan',h=1,target=2,title='Новый склад',kind='tender',days=10,amount=123)
        self.t=100

    def send(self,u,**q):
        return expansion.action(self.db,-1,u,q,self.t)

    def vote(self,u,h,yes=True):
        return self.send(u,op='expandVote',plan=1,h=h,yes=yes)

    def rows(self,u):
        return expansion.info(self.db,-1,u,self.t)['plans']

    def test_bilateral(self):
        self.send('1',**self.q)
        self.assertFalse(self.rows('3'))
        self.assertRaises(ValueError,self.send,'1',**self.q)
        self.assertRaises(ValueError,self.vote,'1',1)
        self.assertRaises(ValueError,self.vote,'3',2)
        self.vote('2',1)
        self.assertEqual(self.rows('3')[0]['state'],'sent')
        self.vote('3',2)
        self.assertTrue(self.rows('2')[1]['canVote'])
        self.vote('2',2)
        self.assertEqual(self.rows('1')[0]['state'],'agreed')
        self.assertRaises(ValueError,self.vote,'2',2)
        self.assertEqual(joint.members(self.db,-1,1),{'1':45,'2':45})
        self.assertEqual(joint.members(self.db,-1,2),{'2':45,'3':45})

    def test_expire(self):
        self.send('1',**self.q)
        self.t+=joint.DURATION
        self.assertRaises(ValueError,self.vote,'2',1)
        self.assertEqual(self.rows('2')[0]['state'],'expired')
        self.assertFalse(self.rows('3'))

    def test_acquisition_stale(self):
        self.send('1',**dict(self.q,kind='acquire'))
        self.db.execute("UPDATE biz_ownership SET bp=bp+1 WHERE u='3'")
        self.assertRaises(ValueError,self.vote,'2',1)
        self.assertEqual(self.rows('1')[0]['state'],'stale')

    def test_franchise_decline(self):
        self.send('1',**dict(self.q,kind='franchise'))
        self.vote('2',1)
        self.vote('3',2,False)
        self.assertEqual(self.rows('1')[0]['state'],'declined')
        self.assertRaises(ValueError,self.vote,'2',2)

    def test_local(self):
        self.send('1',**dict(self.q,kind='mega',target=0))
        self.vote('2',1)
        self.assertEqual(self.rows('1')[0]['state'],'agreed')
        self.assertFalse(self.rows('3'))

    def test_validation(self):
        for bad in [dict(h=2),dict(target=3),dict(target=1),dict(target=0),dict(days=True),dict(amount=-1),dict(title=' ')]:
            self.assertRaises(ValueError,self.send,'1',**dict(self.q,**bad))
