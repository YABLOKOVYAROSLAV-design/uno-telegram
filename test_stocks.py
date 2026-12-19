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

    def test_crypto(self):
        stocks.publish('BTC',5000000,self.t,'Kraken')
        b=dict(op='buy',code='BTC',q=20000,px=500000000,contract='',rev=0)
        a=stocks.account(self.db,1,'1','A',b,self.t)
        self.assertEqual(a['cash'],1999000)
        self.assertEqual(a['positions']['BTC']['q'],20000)
        self.assertRaises(ValueError,stocks.account,self.db,1,'1','A',b,self.t)
        self.assertFalse(stocks.available(stocks.cache['BTC'],self.t+151))
        self.assertEqual(stocks.account(self.db,2,'1','A',{},self.t)['ranking'],[])

    def test_pending(self):
        import tempfile,os
        self.db.commit()
        with tempfile.TemporaryDirectory() as root:
            connect=lambda:sqlite3.connect(os.path.join(root,'x.sqlite'))
            db=connect()
            self.db.backup(db)
            def order(op='view',rev=0,target=0):
                with db:
                    return stocks.account(db,1,'1','A',dict(op=op,code='SBER',q=10,target=target,rev=rev),self.t)
            order('limit',0,900)
            stocks.sweep(connect)
            self.assertEqual(order()['cash'],2000000)
            stocks.publish('SBER',9,self.t,'test')
            stocks.sweep(connect);stocks.sweep(connect)
            self.assertEqual(order()['cash'],1999910)
            order('stop',2,800);order('take',3,1100)
            stocks.publish('SBER',12,self.t,'test')
            stocks.sweep(connect)
            a=order()
            self.assertEqual((a['cash'],a['realized'],a['orders']),(2000030,30,[]))
            db.close()
