import math
import unittest

from grid.evaluate import match_episodes, score_forecasts
from grid.fixture import DAY, HOUR, START, STEP, event_id, stamp
from grid.replay import SCHEMA, decide, deliveries, ingest, latest, validate


def reading(t, voltage=235, load=600):
    return dict(event_id=event_id(t), event_time=stamp(t), load_kw=load, voltage_v=voltage)


class Decisions(unittest.TestCase):
    def setUp(self):
        import sqlite3
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.line = 0

    def deliver(self, t, arrival=None, **kw):
        self.line += 1
        ingest(self.db, (t if arrival is None else arrival, self.line, reading(t, **kw)))

    def get(self, table):
        return [tuple(r) for r in self.db.execute("SELECT * FROM "+table+" ORDER BY 1,2")]

    def test_both_cutoffs_inclusive(self):
        self.deliver(START, START+STEP)
        self.deliver(START+2*STEP)
        self.assertIsNone(latest(self.db, START+STEP-1))
        self.assertEqual(latest(self.db, START+STEP)["id"], event_id(START))
        self.assertEqual(latest(self.db, START+2*STEP)["id"], event_id(START+2*STEP))
        with self.assertRaisesRegex(ValueError,"after receipt"):
            validate(reading(START+STEP),START)

    def test_validation_and_quarantine(self):
        for field,value in [("voltage_v",None),("voltage_v",math.inf),("voltage_v",-1),
                            ("load_kw",float("nan")),("load_kw",True),("load_kw","640"),
                            ("load_kw",10001),("event_id","wrong"),("event_time","yesterday")]:
            with self.subTest(field=field,value=value):
                row = reading(START)
                row[field] = value
                with self.assertRaises(ValueError):
                    validate(row,START)
        with self.assertRaisesRegex(ValueError,"lattice"):
            validate(reading(START+1),START+1)
        ingest(self.db,(START,1,{"bad":2}))
        self.assertEqual(self.get("observations"),[])
        self.assertEqual(self.get("receipts")[0][3:5],("invalid","invalid reading fields"))
        self.assertEqual(validate(reading(START,0,0),START)[-2:],(0,0))
        self.assertEqual(validate(reading(START,500,10000),START)[-2:],(10000,500))

    def test_tie_order_first_valid_wins(self):
        items = deliveries(b'{"arrival_time":"2025-01-01T00:00:01Z"}\n'
                           b'{"arrival_time":"2025-01-01T00:00:00Z"}\n'
                           b'{"arrival_time":"2025-01-01T00:00:00Z"}')
        self.assertEqual([r[1] for r in items],[2,3,1])
        self.deliver(START,voltage=220)
        self.deliver(START,voltage=249)
        decide(self.db,START)
        before = [self.get(t) for t in ("observations","ticks","predictions","transitions")]
        self.deliver(START,arrival=START+1,voltage=220)
        self.assertEqual(before,[self.get(t) for t in ("observations","ticks","predictions","transitions")])
        self.assertEqual([r[3] for r in self.get("receipts")],["accepted","conflict","duplicate"])
        self.assertEqual(self.get("ticks")[0][-1],"low")

    def test_late_reading_and_forecast_alignment(self):
        issue = START+DAY-HOUR
        self.deliver(START, issue+1, load=723)
        self.deliver(issue-STEP, load=603)
        decide(self.db,issue)
        preds = self.get("predictions")
        self.assertEqual(preds[0],(issue,issue+HOUR,"daily",None,None,"lag unavailable at issue"))
        self.assertEqual(preds[1][3:5],(event_id(issue-STEP),603))
        self.deliver(issue,issue+STEP,voltage=217)
        decide(self.db,issue+STEP)
        self.assertEqual(self.get("predictions"),preds)
        self.assertEqual(self.get("ticks")[0][-1],"normal")
        self.assertEqual(self.get("transitions")[0][2],issue+STEP)
        later = issue+HOUR
        self.deliver(START+HOUR, later,load=755)
        decide(self.db,later)
        daily = self.get("predictions")[2]
        self.assertEqual(daily,(later,later+HOUR,"daily",event_id(START+HOUR),755,None))

    def test_unknown_thresholds_reversal_and_recovery(self):
        decide(self.db,START)
        self.assertEqual(self.get("ticks")[-1][-2:],("missing","unknown"))
        for i,v in [(1,225),(2,245),(3,224),(4,224)]:
            self.deliver(START+i*STEP,voltage=v)
            decide(self.db,START+i*STEP)
        for i in [5,6,7]:
            decide(self.db,START+i*STEP)
        self.assertEqual(self.get("ticks")[-2][-2:],("fresh","low"))
        self.assertEqual(self.get("ticks")[-1][-2:],("stale","unknown"))
        self.assertEqual(len(self.get("transitions")),1)
        for i,v in [(8,246),(9,245)]:
            self.deliver(START+i*STEP,voltage=v)
            decide(self.db,START+i*STEP)
        changes = self.db.execute("SELECT action,direction,time FROM transitions ORDER BY time,episode")
        self.assertEqual([tuple(r) for r in changes],[
            ("open","low",START+3*STEP),("end","low",START+8*STEP),
            ("open","high",START+8*STEP),("end","high",START+9*STEP)])


class HandMetrics(unittest.TestCase):
    def test_paired_fixture(self):
        targets = [1,2,3,4,5]
        # Paired errors [+3,-4] and [-1,+2] on targets 1 and 2.
        values = {"persistence":[13,16,None,41,51],"daily":[9,22,31,None,52]}
        rows = [dict(method=m,target=t,value=v,reason="no source" if v is None else None)
                for m,series in values.items() for t,v in zip(targets,series)]
        result = score_forecasts(rows,{1:10,2:20,3:30,4:40},targets)
        for m,mae,rmse in [("persistence",3.5,math.sqrt(12.5)),("daily",1.5,math.sqrt(2.5))]:
            s = result[m]
            self.assertEqual((s["scheduled"],s["issued"],s["scored"],s["paired"],s["excluded_by_pair"]),(5,4,3,2,1))
            self.assertEqual(s["exclusions"],{"no source":1,"missing actual":1})
            self.assertEqual(s["mae_kw"],mae)
            self.assertAlmostEqual(s["rmse_kw"],rmse)

    def test_matching_is_one_to_one_half_open(self):
        labels = [dict(label=name,start=a,end=b,direction="low") for name,a,b in
                  [("A",0,10),("B",4,6),("C",10,15)]]
        episodes = [dict(episode=t,time=t,direction="low") for t in (4,5,6,15)]
        result = match_episodes(episodes,labels)
        self.assertEqual(result,dict(detected={"A":dict(episode=4,delay_seconds=4),
                                                "B":dict(episode=5,delay_seconds=1)},
                                     missed=["C"],unmatched=[6,15]))
