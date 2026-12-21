"""One release: persistency, accounting, access checks and offline match samples."""
import asyncio
import json
import sqlite3
import time
import unittest
from contextlib import closing
from unittest.mock import patch, AsyncMock

import arena
import bank
import business
import city
import sport
import test_business
from test_business import C
import test_p33_sport
from test_p33_sport import USER, NOW, CLUB


class City(unittest.TestCase):
    setUp = test_business.Business.setUp
    act = test_business.Business.act
    safe = test_business.Business.safe

    def change(self,u,op,**args):
        args.setdefault('requestId',str(time.time_ns()))
        return self.act(u,op,**args)

    def test_supply_and_ledger(self):
        farm=self.act('1','buy',kind='farm')['mine'][0]['id']
        cup=self.act('2','buy',kind='coffee')['mine'][0]['id']
        self.change('1','configure',id=farm,ask=800,zone=3,name='Ферма',tariff='normal')
        self.assertRaises(ValueError,self.change,'2','configure',id=farm,ask=10,zone=0,name='Угон',tariff='normal')
        self.assertRaises(ValueError,self.change,'2','supply',id=cup,seller=farm,n=12)
        args=dict(id=cup,seller=farm,n=800,requestId='same-operation-123')
        for _ in range(2):
            v=self.change('2','supply',**args)
        self.assertEqual(self.safe('2'),429200)
        self.assertEqual(v['mine'][0]['delivery'][0],farm)
        self.assertRaises(ValueError,self.change,'2','supply',id=cup,seller=farm,n=800)
        self.assertEqual(self.act('1','view')['mine'][0]['kassa'],800)
        later=self.act('2','view',t=self.t+86400)['mine'][0]
        self.assertEqual(len(later['records']),1)
        _,r,c,w,f,_,_=later['records'][0]
        self.assertEqual(later['kassa'],r-c-w-f)

    def test_groups_and_sponsorship(self):
        for kind in ('kiosk','flowers'):
            self.act('1','buy',kind=kind)
        g=self.change('1','group',name='Группа',badge='◆')
        h=self.change('1','deposit',n=60000)
        self.assertEqual(g['assets']+g['wallet'],h['assets']+h['wallet'])
        self.assertRaises(ValueError,self.change,'2','withdraw',n=1)
        self.assertRaises(ValueError,self.change,'1','withdraw',n=60001)
        self.change('1','sponsor')
        self.assertRaises(ValueError,self.change,'1','sponsor')
        self.change('1','withdraw',n=10000)
        self.assertEqual(self.safe('1'),400000)
        with closing(self.connect()) as db:
            self.assertEqual(city.sponsors(db,C,self.t),['◆ Группа'])
            self.assertFalse(city.sponsors(db,123,self.t))

    def test_auction(self):
        w=bank.week(self.t)+604800
        self.change('1','bid',week=w,t=w+10,n=10000)
        self.assertEqual(self.safe('1'),490000)
        self.change('2','bid',week=w,t=w+20,n=12000)
        self.assertEqual(self.safe('1'),500000)
        self.assertEqual(self.safe('2'),488000)
        for _ in range(2):
            self.act('2','view',t=w+3*86400)
        self.assertRaises(ValueError,self.change,'1','bid',week=w,t=w+3*86400,n=20000)
        with closing(self.connect()) as db:
            self.assertEqual(bank.fund_total(db,C),12000)
            self.assertEqual(city.capital(db,C,'2'),0)

    def test_branch_and_training(self):
        bid=self.act('1','buy',kind='kiosk')['mine'][0]['id']
        self.change('1','branch',id=bid,n=5000,zone=1)
        self.assertRaises(ValueError,self.change,'1','branch',id=bid,n=5000,zone=1)
        self.assertRaises(ValueError,self.change,'2','train',id=bid,level=0,cost=1500)
        b=self.change('1','train',id=bid,level=0,cost=1500)['mine'][0]
        self.assertEqual(self.safe('1'),478500)
        self.assertEqual(b['branches'],[1])
        self.assertEqual(b['plan']['quality'],1)
        self.assertEqual(b['invested'],20000)

    def test_vote(self):
        bid=self.act('1','buy',kind='kiosk')['mine'][0]['id']
        off=self.act('1','offer',id=bid,to='2',pct=50,price=10)['offers'][0]['id']
        self.act('2','accept',offer=off)
        v=self.change('2','vote',id=bid,tariff='high')
        self.assertEqual(v['mine'][0]['plan']['tariff'],'normal')
        v=self.change('1','vote',id=bid,tariff='high')
        self.assertEqual(v['mine'][0]['plan']['tariff'],'high')
        self.assertFalse(v['mine'][0]['vote'])

    def test_clubs_and_restart(self):
        with closing(self.connect()) as db,db:
            for u in ('1','2','3'):
                bank.log(db,C,u,self.t,'award',6000000,6000000,'test')
        for u in ('1','2','3'):
            v=self.act(u,'buy',kind='fc')
            self.change(u,'team',id=v['mine'][0]['id'],role=0,level=0)
        self.assertRaises(ValueError,self.act,'1','buy',kind='fc')
        t=self.t+86400
        g=self.act('1','view',t=t)
        with closing(self.connect()) as db:
            business.schema(db)
        self.assertEqual(g['city']['league'],self.act('2','view',t=t)['city']['league'])
        self.assertEqual(len(g['city']['league']['games']),2)
        self.assertEqual(len(g['city']['league']['ranking']),3)

    def test_all_industries(self):
        with closing(self.connect()) as db,db:
            bank.log(db,C,'1',self.t,'award',80000000,80000000,'test')
            for k in business.KINDS:
                business.buy(db,C,'1',k,self.t)
            business.tick(db,self.t+7*86400)
            self.assertEqual(len(business.view(db,C,'1',self.t+7*86400)['mine']),26)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')


class Sport(unittest.TestCase):
    setUp=test_p33_sport.Sport.setUp
    event=test_p33_sport.Sport.event
    slip=test_p33_sport.Sport.slip
    settle=test_p33_sport.Sport.settle
    connect=test_p33_sport.Sport.connect

    def test_partial_mixed_funding_and_retry(self):
        leg=self.event(23,status='Live',t=NOW-30)
        game=self.feed.events[23]
        game.update(o={8250:1.6},sec=30)
        sid=self.slip([leg],stake=1001,own=401)
        body=dict(cashout=sid,percent=50,original=1001,amount=575)
        def run():
            asyncio.run(sport.cashout10(self.connect,CLUB,USER,body))
        with patch.object(sport.time,'time',return_value=NOW),patch.object(self.feed,'one',AsyncMock(return_value=game)),patch.object(asyncio,'sleep',AsyncMock()):
            run()
            self.assertRaises(sport.Reject,run)
            self.assertEqual(self.db.execute('SELECT stake,pay FROM sp_slip ORDER BY id').fetchall(),[(501,None),(500,575)])
            # The cashed-out half returns its 200 wallet stake and the 30 profit on it (75 x 200/500).
            self.assertEqual(self.db.execute('SELECT own,returned FROM fund12 ORDER BY id').fetchall(),[(201,0),(200,230)])
            self.assertEqual(bank.ingame(self.db,CLUB,USER)['sport'],201)
        game.update(s='Finished')
        self.settle()
        self.settle()
        d=arena.analytics(self.db,CLUB,USER,'all',NOW)
        self.assertEqual(d['records'][0]['net'],576)
        self.assertEqual(d['records'][0]['stake'],1001)
        # The profit (576) is in the wallet at once, less 2 % on the wallet-staked part of it (4).
        self.assertEqual(self.db.execute('SELECT safe FROM b11_user WHERE u=?',(USER,)).fetchone()[0],1572)
        self.assertEqual(bank.balance(self.db,CLUB,USER,bank.week(NOW)),101572)

    def test_cashout_stale_and_changed_score(self):
        leg=self.event(23,status='Live',t=NOW-30)
        g=self.feed.events[23]
        g.update(o={8250:2},sec=30)
        sid=self.slip([leg],stake=100)
        self.assertIsNone(sport.quote10(100,1,[leg],NOW+50))
        async def change(*args):
            g['score']=[4,2]
            return g
        with patch.object(sport.time,'time',return_value=NOW),patch.object(self.feed,'one',change),patch.object(asyncio,'sleep',AsyncMock()):
            with self.assertRaises(sport.Reject):
                asyncio.run(sport.cashout10(self.connect,CLUB,USER,dict(cashout=sid,amount=92)))
        self.assertEqual(self.db.execute('SELECT pay FROM sp_slip').fetchone(),(None,))

    def test_tournament_and_scenarios(self):
        t=bank.week(NOW)+1200
        ids=list(range(1,6))
        for i in ids:
            self.event(i,status='NotStarted',t=t+3600*i)
            self.feed.events[i].update(h='A',a='B',seen=t,sec=0,o={8250:2,8253:2,143:2})
        predict=dict(arena='predict',week=bank.week(t),ids=ids,scores=[[2,0]]*5)
        with self.db:
            sport.member(self.db,CLUB,'2','Борис')
            arena.contest(self.db,CLUB,USER,predict,t)
            second=arena.contest(self.db,CLUB,'2',dict(predict,scores=[[1,0]]*5),t)
            self.assertEqual(second['players'][0]['picks'],[None]*5)
            self.assertRaises(sport.Reject,arena.contest,self.db,CLUB,USER,predict,t+3600)
            for u,v in [(USER,'2'),('2',USER)]:
                duels=arena.contest(self.db,CLUB,u,dict(predict,arena='duel',peer=v),t)
            self.assertTrue(duels['people'][0]['received'])
            q=dict(arena='mix',event=1,start=t+3600,markets=[8250,8253])
            self.assertRaises(sport.Reject,arena.contest,self.db,CLUB,USER,q,t)
            arena.contest(self.db,CLUB,USER,dict(q,markets=[8250,143]),t)
            for x in self.feed.events.values():
                x['s']='Finished'
            arena.resolve(self.db,t+36000,{})
            done=arena.contest(self.db,CLUB,USER,{},t+36000)
            self.assertEqual([p['total'] for p in done['players']],[25,10])
            self.assertEqual(done['bracket'][0]['pairs'][0][-1],'Alice')
            self.assertEqual(done['mixes'][0]['ft'],[2,0])
            self.assertFalse(arena.contest(self.db,88,USER,{},t)['players'])
            self.assertEqual(self.db.execute('SELECT count(*) FROM sp_slip').fetchone()[0],0)

    def test_rounds_by_size(self):
        for size in range(2,10):
            players=[dict(name=str(i),seed=i,scores=[i]*5) for i in range(size)]
            rounds=arena.bracket(players,[{'ft':[2,0]}]*5)
            self.assertEqual(rounds[-1]['pairs'][0][-1],str(min(7,size-1)))
        self.assertEqual(arena.points([2,0],[3,1]),3)
        self.assertEqual(arena.points([2,0],[]),0)
