import json
import math
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from grid.evaluate import evaluate
from grid.fixture import DAY, END, HOUR, SPLIT, START, STEP, generate
from grid.replay import connect, replay
from grid.report import report

ROOT = Path(__file__).resolve().parents[1]
TABLES = ("observations","receipts","ticks","predictions","transitions","progress")


def normalized(db):
    return {name:sorted(tuple(r) for r in db.execute("SELECT * FROM "+name)) for name in TABLES}


class FrozenRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.folder = cls.root/"fixture"
        generate(cls.folder)
        cls.clean = cls.root/"clean.sqlite"
        with closing(connect(cls.clean)) as db:
            replay(db,cls.folder)

    def test_second_feeder_delayed_reading_only_informs_later_decisions(self):
        folder = self.root/"commercial"
        generate(folder, "F20")
        noon = SPLIT + 12*HOUR
        path = self.root/"f20.sqlite"
        def issue(db):
            return [tuple(r) for r in db.execute(
                "SELECT p.*,o.id,o.event,o.arrival,o.load,o.voltage FROM predictions p "
                "LEFT JOIN observations o ON o.id=p.source WHERE issue=? ORDER BY method", (noon,))]
        with closing(connect(path)) as db:
            replay(db, folder, until=noon+STEP, feeder="F20")
            before = issue(db)
            self.assertEqual(len(before), 2)
            self.assertIsNone(db.execute("SELECT id FROM observations WHERE event=?", (noon,)).fetchone())
            self.assertEqual(db.execute("SELECT quality FROM ticks WHERE time=?", (noon,)).fetchone()[0], "stale")
        with closing(connect(path)) as db:
            replay(db, folder, feeder="F20")
            self.assertEqual(issue(db), before)
            later = db.execute(
                "SELECT o.event,o.arrival,p.value,o.load FROM predictions p JOIN observations o ON p.source=o.id "
                "WHERE p.issue=? AND p.method='daily'", (noon+DAY-HOUR,)).fetchone()
            self.assertEqual(tuple(later)[:2], (noon, noon+65*60))
            self.assertEqual(later["value"], later["load"])
            summary, detail = evaluate(db, folder, "F20")
            self.assertTrue(any(ep["ended"] is not None for ep in detail["episodes"]))
            self.assertGreater(summary["telemetry"]["ticks"]["stale"], 0)
            with self.assertRaises(ValueError):
                replay(db, self.folder)

    def test_process_death_rollback_resume_and_repeat(self):
        path = self.root/"recovered.sqlite"
        # The batch at this hour contains an observation, forecast AND alert opening.
        fail_at = SPLIT+DAY+4*HOUR
        code = """
import os,sys
from pathlib import Path
from grid.replay import connect,replay
def crash(t):
    if t==int(sys.argv[3]):
        os._exit(71)
replay(connect(sys.argv[1]),Path(sys.argv[2]),before_commit=crash)
"""
        result = subprocess.run([sys.executable,"-c",code,str(path),str(self.folder),str(fail_at)],cwd=ROOT)
        self.assertEqual(result.returncode,71)
        with closing(connect(path)) as db, closing(connect(self.clean,True)) as clean:
            self.assertEqual(db.execute("SELECT next_tick FROM progress").fetchone()[0],fail_at)
            for table,col in [("ticks","time"),("predictions","issue"),("transitions","time"),
                              ("observations","arrival"),("receipts","arrival")]:
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table} WHERE {col}>=?",(fail_at,)).fetchone()[0],0)
            prefix = [tuple(r) for r in db.execute("SELECT * FROM predictions ORDER BY issue,method")]
            with self.assertRaisesRegex(ValueError,"completed replay"):
                evaluate(db,self.folder)
            replay(db,self.folder)
            expected = normalized(clean)
            self.assertEqual(normalized(db),expected)
            self.assertEqual(prefix,[tuple(r) for r in db.execute("SELECT * FROM predictions WHERE issue<? ORDER BY issue,method",(fail_at,))])
            replay(db,self.folder)
            self.assertEqual(normalized(db),expected)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_scores_against_saved_rows_and_external_truth(self):
        with closing(connect(self.clean,True)) as db:
            summary,data = evaluate(db,self.folder)
            actual = {r["event_time"]:r["load_kw"] for r in map(json.loads,(self.folder/"actuals.jsonl").read_bytes().splitlines())}
            pairs = db.execute("""SELECT strftime('%Y-%m-%dT%H:%M:%SZ',p.target,'unixepoch'),p.value,s.value
                FROM predictions p JOIN predictions s ON p.issue=s.issue WHERE p.method='persistence'
                AND s.method='daily' AND p.target>=? AND p.target<?""",(SPLIT,END)).fetchall()
            self.assertEqual(len(pairs),48)
            for i,method in [(1,"persistence"),(2,"daily")]:
                paired = [r[i]-actual[r[0]] for r in pairs if None not in tuple(r) and r[0] in actual]
                stats = summary["forecasts"][method]
                self.assertEqual(stats["issued"],sum(r[i] is not None for r in pairs))
                self.assertEqual(stats["scored"],sum(r[i] is not None and r[0] in actual for r in pairs))
                self.assertEqual(stats["paired"],len(paired))
                self.assertAlmostEqual(stats["mae_kw"],sum(map(abs,paired))/len(paired))
                self.assertAlmostEqual(stats["rmse_kw"],math.sqrt(sum(x*x for x in paired)/len(paired)))
            opens = [r[0] for r in db.execute("SELECT time FROM transitions WHERE action='open' ORDER BY time")]
            self.assertEqual(opens,[SPLIT+97*STEP,SPLIT+DAY+48*STEP,SPLIT+DAY+182*STEP])
            events = summary["events"]
            self.assertEqual(events["detected"],{"V01":{"episode":opens[0],"delay_seconds":300},
                                                  "V03":{"episode":opens[2],"delay_seconds":0}})
            self.assertEqual(events["missed"],["V02"])
            self.assertEqual(events["unmatched"],[opens[1]])
            self.assertEqual(summary["telemetry"]["monitored_seconds"],(576-8)*STEP)
            self.assertEqual(summary["telemetry"]["receipts"],dict(accepted=563,late=1,conflict=1,duplicate=1,invalid=1))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM predictions p JOIN observations o "
                                       "ON o.id=p.source WHERE o.event>p.issue OR o.arrival>p.issue").fetchone()[0],0)
            html = report(summary,data)
            for word in ["F19:20250102T0755Z","F19:20250102T0805Z","F19:20250103T1545Z","V02","Missed"]:
                self.assertIn(word,html)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM receipts")

    def test_manifest_and_truth_isolation(self):
        alt = self.root/"alt"
        generate(alt)
        (alt/"actuals.jsonl").unlink()
        (alt/"labels.jsonl").unlink()
        with closing(connect(self.root/"partial.sqlite")) as db:
            replay(db,alt,until=START+STEP)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM ticks").fetchone()[0],1)
            (alt/"stream.jsonl").write_bytes(b"{}\n")
            with self.assertRaisesRegex(ValueError,"digest mismatch"):
                replay(db,alt)
            self.assertEqual(db.execute("SELECT next_tick FROM progress").fetchone()[0],START+STEP)
        with closing(connect(self.clean,True)) as db:
            (alt/"actuals.jsonl").write_bytes(b"{}\n")
            with self.assertRaisesRegex(ValueError,"digest mismatch"):
                evaluate(db,alt)
