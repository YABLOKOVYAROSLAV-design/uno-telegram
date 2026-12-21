"""Sport settlement and API behavior using isolated synthetic fixtures."""
import asyncio
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import bank
import sport
from sports_provider import RequestBudget, linked_game, score_pair

NOW = 1_798_000_000
CLUB = 42
USER = 'alice'


class Sport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'sport.sqlite'
        self.db = self.connect()
        self.addCleanup(self.db.close)
        sport.schema(self.db)
        bank.schema(self.db)
        bank.ensure(self.db, CLUB, USER, 'Alice')
        sport.member(self.db, CLUB, USER, 'Alice')
        bank.log(self.db, CLUB, USER, NOW, 'award', 1000, 1000, 'Fixture only')
        self.db.commit()
        self.feed = sport.Feed()
        for name,value in [('feed', self.feed), ('details10', {}), ('cache9', {}), ('locks9', {})]:
            p=patch.object(sport,name,value);p.start();self.addCleanup(p.stop)
        p=patch.object(sport,'notify');p.start();self.addCleanup(p.stop)

    def connect(self):
        return sqlite3.connect(self.path,timeout=5)

    def event(self,i,score=(2,0),league=39,status='Finished',t=NOW-3600):
        self.feed.events[i] = dict(id=i,t=t,s=status,l=league,gid=500+i,score=list(score),
                                   sec=5400,ht=[0,0],seen=NOW,updated=NOW,o={})
        return dict(id=i,t=t,title='A — B',league=sport.L[league],mid=8250,price=2,label='П1')

    def slip(self,legs,k=1,stake=100,own=0):
        with self.db:
            sid=self.db.execute('INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs) VALUES(?,?,?,?,?,?,?,?)',
                     (CLUB,USER,sport.week(NOW),NOW-100,'fixture-nonce-'+str(legs[0]['id']),k,stake,json.dumps(legs))).lastrowid
            if own:
                bank.log(self.db,CLUB,USER,NOW,'stake',own,-own,'Fixture stake')
                self.db.execute('INSERT INTO fund12(id,own,gain,credit,contract) VALUES(?,?,?,?,?)',(sid,own,0,0,''))
        return sid

    def settle(self,now=NOW):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            return sport.settle(self.db,now)

    def result(self,sid):
        p,raw=self.db.execute('SELECT pay,legs FROM sp_slip WHERE id=?',(sid,)).fetchone()
        return p,json.loads(raw)

    def wallet(self):
        return self.db.execute('SELECT safe FROM b11_user WHERE c=? AND u=?',(CLUB,USER)).fetchone()[0]

    def test_single_atomic_payout_restart(self):
        sid=self.slip([self.event(1)],own=100)
        self.assertEqual(self.wallet(),900)
        self.settle()
        self.assertEqual(self.result(sid)[0],200)
        self.assertEqual(self.result(sid)[1][0]['resolution'],'finished')
        # Stake 100 back, 2 % of the 100 profit to the fund, the profit itself at once: 900+100-2+100.
        self.assertEqual(self.wallet(),1098)
        self.feed.events.clear()
        with self.connect() as restarted:
            restarted.execute('BEGIN IMMEDIATE')
            sport.settle(restarted,NOW+3600)
        self.assertEqual(self.wallet(),1098)
        self.assertEqual(self.db.execute('SELECT returned FROM fund12 WHERE id=?',(sid,)).fetchone()[0],200)   # stake and its profit

    def test_profit_paid_at_once_across_monday(self):
        # A coupon from last week settles this week while another coupon of last week is still open:
        # its profit goes to the wallet with the settlement, not when the whole week is over.
        later=NOW+8*86400
        won=self.slip([self.event(1,t=later-7200)],own=100)
        open_=self.slip([self.event(2,status='Live',t=later-600)],stake=50)
        self.assertLess(bank.week(NOW),bank.week(later))
        self.settle(later)
        self.assertEqual(self.result(won)[0],200)
        self.assertIsNone(self.result(open_)[0])
        # 900 + stake 100 back + profit 100 - 2 % of it: the open freebet coupon holds nothing back.
        self.assertEqual(self.wallet(),900+100+100-2)
        self.feed.events[2].update(s='Finished')
        self.settle(later+60)
        self.assertEqual(self.wallet(),900+100+100-2+50)   # the freebet coupon's 50 profit follows at once

    def test_express_and_system(self):
        a,b,c=self.event(1),self.event(2),self.event(3,(0,1))
        b['price']=3;c['price']=4
        express=self.slip([a,b,c],3,300)
        system=self.slip([b,a,c],2,300)
        self.settle()
        self.assertEqual(self.result(express)[0],0)
        self.assertEqual(self.result(system)[0],600)

    def test_cancelled_and_timeout(self):
        a=self.event(1,status='Cancelled')
        b=self.event(2,status='NotStarted')
        sid=self.slip([a,b],2,100)
        self.assertEqual(self.settle(),{2:b['t']})
        self.assertIsNone(self.result(sid)[0])
        self.assertEqual(self.result(sid)[1][0]['resolution'],'cancelled')
        self.settle(b['t']+172800)
        self.assertEqual(self.result(sid)[0],100)
        self.assertEqual(self.result(sid)[1][1]['resolution'],'no_result')

    def test_wrong_date_or_id_never_settles_as_win(self):
        a=self.event(1,league=2)
        sid=self.slip([a])
        game=dict(id=501,dateUtc=datetime.fromtimestamp(a['t'],timezone.utc).isoformat(),
                  statusName='FinishedAfterPenalties',homeFTResult=0,awayFTResult=0)
        self.assertFalse(self.feed.accept_ft(1,dict(game,id=502)))
        self.assertFalse(self.feed.accept_ft(1,dict(game,dateUtc=datetime.fromtimestamp(a['t']+86400,timezone.utc).isoformat())))
        self.assertEqual(self.settle(),{1:a['t']})
        self.assertIsNone(self.result(sid)[0])
        self.assertTrue(self.feed.accept_ft(1,game))
        self.settle()
        self.assertEqual(self.result(sid)[0],0)
        self.assertEqual(self.result(sid)[1][0]['resolution'],'confirmed90')

    def test_rollback_refund_and_retry(self):
        sid=self.slip([self.event(1)],own=100)
        real=bank.refund
        def fail(*a):
            real(*a)
            raise RuntimeError('synthetic interruption')
        with patch.object(bank,'refund',side_effect=fail),self.assertRaises(RuntimeError):
            self.settle()
        self.assertIsNone(self.result(sid)[0])
        self.assertEqual(self.wallet(),900)
        self.settle()
        self.assertEqual(self.wallet(),1098)
        self.assertEqual(self.result(sid)[0],200)

    def test_existing_nonce_recovered_before_fetch(self):
        a=self.event(1)
        sid=self.slip([a])
        self.feed.events.clear()
        with patch.object(sport.time,'time',return_value=NOW):
            self.assertEqual(asyncio.run(sport.place(self.connect,CLUB,USER,dict(k=1,stake=100,picks=[a],nonce='fixture-nonce-1'))),sid)
        self.assertEqual(self.db.execute('SELECT count(*) FROM sp_slip').fetchone()[0],1)

    def test_cached_provider_and_pause(self):
        async def run():
            with patch.object(self.feed,'get',AsyncMock(return_value={'sample':1})) as get:
                a,b=await asyncio.gather(sport.fetch9('games/501',120),sport.fetch9('games/501',120))
                self.assertEqual(a,b);self.assertEqual(get.await_count,1)
                key=('games/501',())
                sport.cache9[key]=(0,a[0],a[1])
                self.feed.budget.until=sport.time.time()+100
                self.assertEqual(await sport.fetch9('games/501',120),a)
                self.assertEqual(get.await_count,1)
        asyncio.run(run())

    def test_pending_reason_and_stale_live(self):
        leg=self.event(1,status='Live')
        self.feed.events[1]['seen']=NOW-100
        out=sport.read10(leg,NOW)
        self.assertIn('задерживаются',out['hint'])
        self.assertNotIn('project',out)
        self.feed.events[1]['t']+=86400
        out=sport.read10(leg,NOW)
        self.assertIn('дату',out['hint'])
        self.assertEqual(out['resultDeadline'],leg['t']+172800)


class Provider(unittest.TestCase):
    def test_minute_reserve_and_retry_after(self):
        b=RequestBudget(5,reserve=2)
        self.assertTrue(all(b.allow(100) for _ in range(3)))
        self.assertFalse(b.allow(100))
        self.assertTrue(b.allow(100,True));self.assertTrue(b.allow(100,True))
        self.assertFalse(b.allow(100,True))
        self.assertTrue(b.allow(160))
        b.observe(429,{'Retry-After':'120'},160)
        self.assertFalse(b.allow(279,True))
        self.assertTrue(b.allow(280,True))

    def test_daily_cap_and_failure_backoff(self):
        b=RequestBudget(90,daily=2)
        self.assertTrue(b.allow(100));self.assertTrue(b.allow(101))
        self.assertFalse(b.allow(102,True));self.assertFalse(b.allow(86499))
        self.assertTrue(b.allow(86500))
        b.observe(500,{},86500)
        self.assertFalse(b.allow(86501,True))
        self.assertTrue(b.allow(86502,True))

    def test_mapping_and_score_validation(self):
        e=dict(id=1,t=NOW,gid=None)
        g=dict(id=501,mappings={'pari':['1']},dateUtc=datetime.fromtimestamp(NOW,timezone.utc).isoformat())
        self.assertTrue(linked_game(e,g))
        self.assertFalse(linked_game(e,dict(g,mappings={'pari':['2']})))
        self.assertFalse(linked_game(e,dict(g,dateUtc=None)))
        self.assertTrue(score_pair([0,2]))
        for v in [(True,2),[-1,2],['0',2],[2],None]:self.assertFalse(score_pair(v))
