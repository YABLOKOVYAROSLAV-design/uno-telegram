import sqlite3,unittest,stocks

class Exchange(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        stocks.schema(self.db)
        self.t=30000000
    def run_order(self,op='view',code='SBER',q=1,rev=0,c=1):
        return stocks.account(self.db,c,'1',dict(op=op,code=code,q=q,rev=rev,tick=self.t),self.t*60)
    def test_orders(self):
        a=self.run_order('buy',q=3)
        px=a['quotes']['SBER']['series'][-1]
        self.assertEqual(a['cash'],stocks.START-3*px)
        self.assertRaises(ValueError,self.run_order,'buy')
        self.assertEqual(self.run_order(c=2)['cash'],stocks.START)
        self.assertEqual(self.run_order('close',rev=1)['positions']['SBER']['q'],2)
        self.assertEqual(self.run_order('close',q=2,rev=2)['cash'],stocks.START)
    def test_short(self):
        a=self.run_order('short','RI')
        self.t=a['end']
        b=self.run_order()
        self.assertFalse(b['positions'])
        self.assertEqual(b['cash'],stocks.START+a['history'][0]['px']-b['history'][0]['px'])
        self.assertEqual(self.run_order()['rev'],2)
    def test_reject(self):
        for args in [('short','SBER'),('buy','AAPL',100001),('buy','RI',-1),('close','RI'),('buy','SBER',True),('buy','AAPL',1000)]:
            self.assertRaises(ValueError,self.run_order,*args)
        self.assertRaises(ValueError,stocks.account,self.db,1,'1',dict(op='buy',code='RI',q=1,rev=0,tick=self.t-1),self.t*60)
