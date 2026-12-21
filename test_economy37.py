"""Financial cutover regression suite. No live files, bot, or remote feeds."""
import asyncio
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import bank
import business
import economy
import panel
import server
import sport

C = -101
T = bank.midnight('2026-12-21') + 18*3600


class Club37(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)/'copies'
        override=patch.object(server,'DB',str(Path(temp.name)/'game.sqlite'))
        override.start()
        self.addCleanup(override.stop)
        server.setup()
        self.db=db=server.connect()
        self.addCleanup(db.close)
        with db:
            for c in (C,-202):
                db.execute("INSERT INTO rooms VALUES(?,?,'{}')",(str(c),c))
                for u in '123':
                    bank.ensure(db,c,u,'User '+u)
                    bank.log(db,c,u,T-300,'award',900000,900000,'old')
                db.execute("INSERT INTO vault_save VALUES(?,'1',5050,?,0)",(c,T))
                db.execute("INSERT INTO inv_acct(c,u,rub) VALUES(?,'1',140000)",(c,))
                db.execute("INSERT INTO inv_pos VALUES(?,'1','test',10,20,?)",(c,T))
                db.execute("INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs) VALUES(?,'1',0,?,'old',1,200,'[]')",(c,T))
                db.execute("INSERT INTO arcade13 VALUES(?,'2','',0,7,?)",(c,json.dumps(dict(round={'pay':12345}))))
                db.execute("INSERT INTO jackpot VALUES(?,77777,50000,?)",(c,T))
                db.execute("INSERT INTO jackpot_day VALUES(?,'2026-01-01',5000)",(c,))
                business.buy(db,c,'2','store',T-150)
                db.execute("UPDATE b11_user SET equip=? WHERE c=? AND u='1'",('{"back":"back2"}',c))
            db.execute("DELETE FROM club_messages")

    def launch(self):
        return economy.launch(server.connect,self.folder,None,True,T)

    def safe(self,u='1',c=C):
        return bank.first(self.db,"SELECT safe FROM b11_user WHERE c=? AND u=?",c,u)

    def test_all_once_backup_post_and_future_room(self):
        db=self.db
        self.assertEqual(self.launch(),[(3,600000)]*2)
        self.assertEqual(self.launch(),[])
        path,=self.folder.glob('*.sqlite')
        with closing(sqlite3.connect(path)) as copy:
            self.assertEqual(copy.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(copy.execute('SELECT count(*) FROM biz').fetchone()[0],2)
            self.assertEqual(copy.execute('SELECT min(safe) FROM b11_user').fetchone()[0],795000)
        self.assertEqual(db.execute('SELECT count(*) FROM club_messages').fetchone()[0],2)
        self.assertEqual(bank.persona(db,C,'1'),dict(back='back2'))
        for table in ('inv_pos','sp_slip','vault_save','biz','biz_log','biz_share','jackpot','jackpot_day'):
            self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertEqual(db.execute('SELECT sum(rub) FROM inv_acct').fetchone()[0],0)
        self.assertEqual(db.execute('SELECT min(rev) FROM arcade13').fetchone()[0],8)
        server.setup()
        with db:
            db.execute("INSERT INTO rooms VALUES('new',-333,'{}')")
            bank.ensure(db,-333,'1','Player')
            bank.ensure(db,-333,'1','Player 1')
        self.assertEqual(self.safe(c=-333),200000)
        self.assertEqual(self.launch(),[])
        self.assertEqual(self.safe(),200000)
        self.assertEqual(self.safe('2',-202),200000)

    def test_fail_closed_and_rollback(self):
        with patch.object(economy,'backup_locked',side_effect=OSError):
            with self.assertRaises(OSError):self.launch()
        self.assertEqual(self.safe(),900000)
        self.db.execute("""CREATE TRIGGER stop37 BEFORE INSERT ON economy37 WHEN (SELECT count(*) FROM economy37)>0
                         BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        with self.assertRaises(sqlite3.IntegrityError):self.launch()
        self.assertEqual(self.safe(),900000)
        self.assertEqual(self.safe(c=-202),900000)
        self.assertFalse(self.db.execute("SELECT * FROM club_messages").fetchall())

    def test_week_streak_dividends_and_tax(self):
        self.launch()
        db=self.db
        with db:
            for i in range(7):
                for _ in range(2):bank.daily(db,C,'1',T+i*bank.DAY)
            self.assertEqual(self.safe(),220000)
            for k in ('rake','interest','tax','sportfee','loanfee','invest','biz','admin'):
                bank.to_fund(db,C,'1',T,k,1000,k)
            for _ in range(3):bank.settle(db,T+bank.WEEK)
            self.assertEqual(self.safe(),251000)
            self.assertEqual(self.safe('2'),231000)
            self.assertEqual(bank.fund_total(db,C),5000)
            bank.daily(db,C,'1',T+8*bank.DAY)
            self.assertEqual(economy.summary(db,C,'1',T+8*bank.DAY)['run'],1)
            self.assertEqual([bank.wealth_tax(x,economy.TAX) for x in (300000,1000000,5000000,6000000)],[0,7000,87000,117000])
        economy.review(server.connect,self.folder,T+14*bank.DAY)
        economy.review(server.connect,self.folder,T+14*bank.DAY)
        self.assertEqual(len(list(self.folder.glob('review-*.sqlite'))),1)

    def test_bank_rate_cap_and_partial_collection(self):
        self.launch()
        db=self.db
        with db:
            business.buy(db,C,'1','store',T)
            self.assertEqual(bank.vault(db,C,'1',T+2*bank.WEEK-1)['cap'],0)
            when=T+2*bank.WEEK
            self.assertEqual(bank.vault(db,C,'1',when)['cap'],52500)
            bank.log(db,C,'1',when,'award',1000000,1000000,'test')
            business.buy(db,C,'1','office',when)
            v=bank.vault(db,C,'1',when)
            amount,_=bank.change(db,C,'1',when,'borrow',150000,v)
            bank.log(db,C,'1',when,'borrow',amount,amount,'test')
            due=when+bank.WEEK
            self.assertEqual(bank.loan(db,C,'1',due)['owed'],157500)
            db.execute("UPDATE b11_user SET safe=10000 WHERE c=? AND u='1'",(C,))
            bank.collect(db,due)
            self.assertEqual(bank.loan(db,C,'1',due)['owed'],147500)
            self.assertEqual(self.safe(),0)
            bank.log(db,C,'1',due,'award',147500,147500,'test')
            bank.collect(db,due+120)
            self.assertIsNone(bank.loan(db,C,'1',due+120))
            self.assertEqual(bank.fund_total(db,C),105000+280000+7500)

    def test_business_payments_discount_and_caps(self):
        self.launch()
        db=self.db
        with db:
            business.buy(db,C,'1','store',T)
            b=business.view(db,C,'1',T)['mine'][0]
            self.assertEqual(b['revenue'],[4480,7200])
            self.assertEqual(b['next'][0],31500)
            with patch.object(business,'randbelow',return_value=50):
                business.tick(db,T+4*bank.DAY)
                business.tick(db,T+4*bank.DAY)
            self.assertEqual(self.safe(),95000+4*(4530-1800))
            business.sell(db,C,'1',b['id'],T+4*bank.DAY)
            self.assertEqual(self.safe(),95000+4*2730+84000)
            business.pool_start(db,C,'1','slots',36000,T)
            pid=business.open_pool(db,C,'slots')
            for u in '23':business.pledge(db,C,u,pid,36000,T)
            slots=business.live(db,C,'slots')[0]
            self.assertEqual(slots['invested'],108000)
            self.assertEqual(business.earn(db,slots,100000,T,'no loss',0),0)
            self.assertEqual(business.earn(db,slots,10000000,T,'partial',500),500)
            self.assertEqual(business.earn(db,slots,10000000,T,'loss',200000),29500)

    def test_win_and_season(self):
        self.launch()
        db=self.db
        for d in range(3):
            with patch('time.time',return_value=T+d*bank.DAY),db:
                for rev in (1,2):
                    bank.finish(db,C,dict(zip('123','ABC')),list('123'),['1'],'uno',10*d+rev)
                    bank.finish(db,C,dict(zip('123','ABC')),list('123'),['2'],'mafia',10*d+rev)
        with db:
            bank.settle(db,T+bank.WEEK)
            self.assertEqual(self.safe('1'),269000)
            self.assertEqual(self.safe('2'),257000)
            bank.settle(db,T+56*bank.DAY)
            self.assertEqual(bank.first(db,'SELECT count(*) FROM seasons37 WHERE c=?',C),3)

    def test_coupon_no_freebet_and_correct_match(self):
        self.launch()
        db=self.db
        self.assertEqual(bank.weekly(db,C,'1',bank.week(T)),0)
        leg=dict(id=7,mid=8250,t=T,title='A — B',price=2,label='П1')
        self.assertFalse(panel.same_leg(leg,dict(leg,t=T+600)))
        self.assertEqual(sport.stamp('2026-12-21T15:00:00'),sport.stamp('2026-12-21T18:00:00+03:00'))
        with db,patch.object(sport,'feed',sport.Feed()):
            w=bank.week(T)
            sid=db.execute("INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs) VALUES(?,'1',?,?,'nonce',1,10000,?)",(C,w,T-6,json.dumps([leg]))).lastrowid
            bank.fund(db,C,'1',w,T-6,sid)
            self.assertEqual(bank.balance(db,C,'1',w),190000)
            sport.feed.events[7]=dict(id=7,t=T+86400,l=39,s='Finished',score=[2,0],sec=5400)
            self.assertFalse(panel.ready(leg,T+8000))
            sport.settle(db,T+8000)
            self.assertEqual(self.safe(),190000)
            sport.feed.events[7]['t']=T
            sport.settle(db,T+8100)
            sport.settle(db,T+8200)
            self.assertEqual(self.safe(),209800)
            self.assertEqual(bank.fund_total(db,C),200)

    def test_existing_messages_and_legacy_loan_upgrade(self):
        db=self.db
        with db:
            db.execute("INSERT INTO club_messages(chat,game,room,text) VALUES(?,'home','x','keep')",(C,))
            db.execute("INSERT INTO club_messages(chat,game,room,text) VALUES(?,'business','x','old purchase')",(C,))
            ddl=bank.first(db,"SELECT sql FROM sqlite_master WHERE name='vault_loan'")
            db.execute('DROP TABLE vault_loan')
            db.execute(ddl.replace('charge>=0','charge BETWEEN 0 AND 100000'))
            db.execute("INSERT INTO vault_loan VALUES(21,?,'1',?,?,?,?,1500,99000,0,99500,1)",(C,T,T,T+604800,T+604800))
        server.setup()
        self.assertEqual(bank.first(db,'SELECT charge FROM vault_loan WHERE id=21'),99500)
        self.launch()
        server.setup()
        self.launch()
        self.assertEqual(bank.first(db,'SELECT count(*) FROM vault_loan'),0)
        self.assertEqual(bank.first(db,"SELECT count(*) FROM club_messages WHERE text='keep'"),1)
        self.assertEqual(bank.first(db,"SELECT count(*) FROM club_messages WHERE text='old purchase'"),0)
        self.assertEqual(bank.first(db,"SELECT count(*) FROM club_messages WHERE text LIKE 'P28 Club · старт %'"),2)
        with closing(sqlite3.connect(next(self.folder.glob('*.sqlite')))) as copy:
            self.assertEqual(bank.first(copy,'SELECT principal FROM vault_loan WHERE id=21'),99000)

    def test_ticket_confirmation_and_retry(self):
        self.launch()
        game=dict(id=7,l=39,t=T+2100,h='A',a='B',s='NotStarted',score=[None,None],sec=0,seen=T,updated=T,o={8250:1.75})
        pick=dict(id=7,t=T+2100,s='NotStarted',mid=8250,score=[None,None],price=1.75)
        coupon=dict(nonce='abc123456789',picks=[pick],k=1,stake=1000,fromSafe=1000)
        feed=sport.Feed()
        async def submit(q):
            return await sport.place(server.connect,C,'1',q)
        with patch.object(sport,'feed',feed),patch('time.time',return_value=T):
            async def changed(i,urgent):
                feed.events[i]=dict(game,h='other')
                return feed.events[i]
            feed.events[7]=game
            with patch.object(feed,'one',changed),self.assertRaises(sport.Reject):asyncio.run(submit(coupon))
            feed.events[7]=game
            with patch.object(feed,'one',return_value=game):
                for invalid in (dict(coupon,fromSafe=0),dict(coupon,stake=200001,fromSafe=200001)):
                    with self.assertRaises(sport.Reject):asyncio.run(submit(invalid))
                self.assertEqual(self.safe(),200000)
                sid=asyncio.run(submit(coupon))
                self.assertEqual(asyncio.run(submit(coupon)),sid)
                self.assertEqual(self.safe(),199000)
            with self.db:
                sport.member(self.db,C,'1','A')
                feed.events[7]=dict(game,s='Finished',score=[2,0],sec=5400)
                sport.settle(self.db,T+9900)
                self.assertEqual(self.safe(),200735)
                self.assertEqual(sport.numbers9(self.db,C,'1')['net'],735)
                self.assertEqual(sport.board(self.db,C,bank.week(T))[0]['profit'],735)

    def test_supply_cut_once_from_daily_revenue(self):
        self.launch()
        db=self.db
        with db:
            business.buy(db,C,'1','coffee',T)
            buyer=business.live(db,C,'coffee')[0]
            business.buy(db,C,'2','kiosk',T)
            seller=business.live(db,C,'kiosk')[0]
            db.execute("INSERT INTO city_contract VALUES(?,?,?,?,?)",(buyer['id'],seller['id'],500,T,bank.day(T+7*bank.DAY)))
            before=self.safe('2')
            with patch.object(business,'randbelow',return_value=50):
                business.coffee_day(db,buyer,bank.day(T),T)
            updated=business.row(db,buyer['id'])
            cut=updated['total_in']*5//100
            self.assertGreater(cut,0)
            self.assertEqual(self.safe('2'),before+cut)
            self.assertEqual(updated['week_cost'],business.KINDS['coffee']['cost']+cut)
