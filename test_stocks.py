import sport,club
import sqlite3,unittest,stocks,bank,time
class Exchange(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        club.schema(self.db);sport.schema(self.db);bank.schema(self.db);stocks.schema(self.db)
        self.t=int(time.time())
        stocks.cache.clear()
        self.addCleanup(stocks.cache.clear)
        stocks.publish('SBER',10,self.t,'test')
        self.trade()
        self.db.execute('UPDATE b11_user SET safe=2000000')
    def trade(self,op='view',q=1,rev=0,px=1000):
        return stocks.account(self.db,1,'1','A',dict(op=op,code='SBER',q=q,rev=rev,px=px,contract=''),self.t)
    def test_orders(self):
        self.assertEqual(self.trade('buy',200000)['cash'],0)
        self.assertRaises(ValueError,self.trade,'buy',1,1)
        self.assertRaises(ValueError,self.trade,'close',1,0)
        stocks.publish('SBER',12,self.t,'test')
        self.assertRaises(ValueError,self.trade,'close',1,1)
        self.assertEqual(self.trade('close',200000,1,1200)['cash'],2400000)
        self.assertEqual(self.trade()['realized'],400000)
    def test_stale(self):
        self.t+=1900
        self.assertRaises(ValueError,self.trade,'buy')
        self.assertEqual(self.trade()['cash'],2000000)
    def test_rounding(self):
        stocks.publish('SBER',10.23,self.t,'test')
        self.assertEqual(self.trade('buy',2,0,1023)['cash'],1999979)
        self.assertEqual(self.trade('close',2,1,1023)['cash'],1999999)
