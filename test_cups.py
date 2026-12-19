"""National cups in the football line. Run with python -m unittest test_cups."""
from contextlib import closing
from pathlib import Path
from unittest import TestCase
import json
import sqlite3
import tempfile

import bank
import club
import sport


def item(tour, eid=501, home=2, away=1, sec=7200, status='Finished'):
    return dict(matchInfo=dict(tournament=tour, eventId=eid, status=status, homeTeam=dict(name='A'), awayTeam=dict(name='B'),
                               startDate='2026-12-16T18:00:00Z', homeScore=home, awayScore=away, liveSeconds=sec, mappings={}),
                currentOdds=[dict(id=8250, value=2.0)])


class Cups(TestCase):
    def setUp(self):
        self.saved = dict(sport.found), set(sport.fresh), dict(sport.feed.events), dict(sport.feed.regular)
        sport.found.clear(); sport.fresh.clear()

    def tearDown(self):
        found, fresh, events, regular = self.saved
        sport.found.clear(); sport.found.update(found)
        sport.fresh.clear(); sport.fresh.update(fresh)
        sport.feed.events = events; sport.feed.regular = regular

    def test_recognise(self):
        self.assertEqual(sport.league_of(dict(id=11918)), 39)
        self.assertEqual(sport.league_of(dict(id=1, mappings=dict(sstats=['237']))), 237)
        self.assertEqual(sport.league_of(dict(id=2, name='Кубок России. Путь РПЛ')), 237)
        self.assertEqual(sport.league_of(dict(id=3, name='England. FA Cup')), 45)
        self.assertEqual(sport.league_of(dict(id=4, name='Carabao Cup')), 48)
        self.assertEqual(sport.league_of(dict(id=5, name='Copa del Rey')), 143)
        self.assertIsNone(sport.league_of(dict(id=6, name='FA Cup Women')))
        self.assertIsNone(sport.league_of(dict(id=7, name='DFB-Pokal Frauen')))
        self.assertIsNone(sport.league_of(dict(id=8, name='Scottish League Cup')))
        self.assertIsNone(sport.league_of(dict(id=9, name='Supercopa de España')))
        self.assertEqual(sport.found, {1: 237, 2: 237, 3: 45, 4: 48, 5: 143})
        self.assertEqual(sport.parse(item(dict(id=2, name='Кубок России')), 0)['l'], 237)

    def test_remembered_after_restart(self):
        sport.league_of(dict(id=77, name='Coppa Italia'))
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        with closing(sqlite3.connect(Path(tmp.name) / 'cups.sqlite')) as db, db:
            sport.schema(db)
            db.execute('INSERT OR REPLACE INTO sp_cups VALUES(?,?)', (77, sport.found[77]))
            sport.found.clear()
            sport.schema(db)
        self.assertEqual(sport.found, {77: 137})

    def test_settles_on_regular_time(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        with closing(sqlite3.connect(Path(tmp.name) / 'cups.sqlite')) as db, db:
            club.schema(db); sport.schema(db); bank.schema(db)
            db.execute("CREATE TABLE rooms(key TEXT PRIMARY KEY,chat INTEGER UNIQUE,state TEXT NOT NULL)")
            x = sport.parse(item(dict(id=2, name='Кубок России')), 0)
            sport.feed.events = {x['id']: x}; sport.feed.regular = {}
            leg = dict(id=x['id'], t=x['t'], mid=8250, price=2.0)
            db.execute('INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs) VALUES(-1,"1",-1,0,"n",1,100,?)', (json.dumps([leg]),))
            # 2:1 after extra time: not settled until the 90-minute score is confirmed.
            self.assertIn(x['id'], sport.settle(db, x['t'] + 9000))
            self.assertIsNone(db.execute('SELECT pay FROM sp_slip').fetchone()[0])
            sport.feed.regular[x['id']] = [1, 1]
            sport.settle(db, x['t'] + 9100)
            self.assertEqual(db.execute('SELECT pay FROM sp_slip').fetchone()[0], 0)

    def test_missing_mapping_system(self):
        with closing(sqlite3.connect(':memory:')) as db,db:
            club.schema(db);sport.schema(db);bank.schema(db)
            leg=dict(league='Кубок Франции',title='Thaon — Quevilly',id=9001,t=1797690600,mid=8253,price=1.53)
            self.assertFalse(sport.verified_leg(dict(leg,t=leg['t']+86400)))
            legs=[leg]+[dict(id=j,t=leg['t'],mid=8250,price=1.5) for j in range(5)]
            db.execute("INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs) VALUES(-1,'1',-1,0,'n',4,20000,?)",(json.dumps(legs),))
            sport.settle(db,1797699000)
            raw,pay=db.execute('SELECT legs,pay FROM sp_slip').fetchone()
            self.assertEqual(json.loads(raw)[0]['r'],-1)
            self.assertIsNone(pay)

    def test_racing_regulation(self):
        leg=dict(league='Кубок Франции',title='Racing Paris — Le Havre',id=9002,t=1797699600,mid=8253,price=1.8)
        event=dict(t=leg['t'],s='Finished',score=[1,2],l=66,sec=5700)
        now=leg['t']+9000
        self.assertFalse(sport.racing_ft(leg,dict(event,score=[2,1]),now))
        self.assertFalse(sport.racing_ft(leg,dict(event,s='Live'),now))
        with closing(sqlite3.connect(':memory:')) as db,db:
            club.schema(db);sport.schema(db);bank.schema(db)
            sport.feed.events[9002]=event
            legs=[dict(price=p,r=1) for p in (1.27,1.8,1.93,2.12,1.88)]+[dict(id=9003,t=now,mid=8250,price=2.1)]
            legs[1]=leg
            db.execute("INSERT INTO sp_slip(c,u,w,t,nonce,k,stake,legs) VALUES(-1,'1',-1,0,'n',4,20000,?)",(json.dumps(legs),))
            sport.settle(db,now)
            raw,pay=db.execute('SELECT legs,pay FROM sp_slip').fetchone()
            legs=json.loads(raw)
            self.assertEqual(legs[1]['r'],1)
            self.assertIsNone(pay)
            legs[-1]['r']=-1
            self.assertEqual(sport.payout(20000,4,legs),67175)
