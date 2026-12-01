"""Read saved decisions and join held-out truth only after replay."""
import json
import math
from collections import Counter
from statistics import mean

from .fixture import END, HOUR, SPLIT, STEP, check_contract, encoded, epoch, locked, sha, verified

METHODS = ("persistence", "daily")


def score_forecasts(rows, actuals, targets):
    by_key = {(r["target"], r["method"]): r for r in rows}
    scores, errors = {}, {}
    for method in METHODS:
        residuals, reasons = {}, Counter()
        issued = 0
        for t in targets:
            row = by_key[t, method]
            if row["value"] is None:
                reasons[row["reason"]] += 1
                continue
            issued += 1
            if actuals.get(t) is None:
                reasons["missing actual"] += 1
                continue
            residuals[t] = row["value"] - actuals[t]
        errors[method] = residuals
        scores[method] = dict(scheduled=len(targets), issued=issued, scored=len(residuals),
                              exclusions=dict(reasons))
    shared = sorted(set(errors["daily"]) & set(errors["persistence"]))
    for method, residuals in errors.items():
        values = [residuals[t] for t in shared]
        scores[method].update(paired=len(values), excluded_by_pair=len(residuals)-len(values),
                              mae_kw=mean(map(abs, values)) if values else None,
                              rmse_kw=math.sqrt(mean(x*x for x in values)) if values else None)
    return scores


def match_episodes(episodes, labels):
    matched, unmatched = {}, []
    for ep in sorted(episodes, key=lambda x: x["time"]):
        for label in sorted(labels, key=lambda x: (x["start"], x["label"])):
            key = label["label"]
            if (key not in matched and ep["direction"] == label["direction"]
                    and label["start"] <= ep["time"] < label["end"]):
                matched[key] = dict(episode=ep["episode"], delay_seconds=ep["time"]-label["start"])
                break
        else:
            unmatched.append(ep["episode"])
    missed = [label["label"] for label in labels if label["label"] not in matched]
    return dict(detected=matched, missed=missed, unmatched=unmatched)


def rows(db, sql, params=()):
    return [dict(row) for row in db.execute(sql, params)]


def evaluate(db, folder, feeder="F19"):
    manifest = locked(feeder)
    check_contract(manifest)
    state = db.execute("SELECT * FROM progress").fetchone()
    if (state is None or state["identity"] != sha(encoded(manifest)) or state["next_tick"] != END
            or state["cursor"] != manifest["rows"]["stream.jsonl"]):
        raise ValueError("a completed replay of this release is required")
    def truth(name):
        return [json.loads(line) for line in verified(folder/name, manifest).splitlines()]
    actuals = {epoch(r["event_time"]): r["load_kw"] for r in truth("actuals.jsonl")}
    labels = [dict(r, start=epoch(r["start"]), end=epoch(r["end"])) for r in truth("labels.jsonl")]
    labels = [r for r in labels if SPLIT <= r["start"] < END]
    bounds = (SPLIT, END)
    predictions = rows(db, "SELECT p.*,o.event,o.arrival FROM predictions p LEFT JOIN observations o "
                           "ON o.id=p.source WHERE target>=? AND target<? ORDER BY target,method", bounds)
    episodes = rows(db, """SELECT a.*, b.time AS ended,b.reason AS end_reason,b.source AS end_source,
                         o.event,o.arrival FROM transitions a LEFT JOIN transitions b
                         ON a.episode=b.episode AND b.action='end' JOIN observations o ON a.source=o.id
                         WHERE a.action='open' AND a.time>=? AND a.time<? ORDER BY a.time""", bounds)
    ticks = rows(db, "SELECT t.*,o.event,o.arrival,o.load,o.voltage FROM ticks t LEFT JOIN observations o "
                     "ON o.id=t.source WHERE time>=? AND time<? ORDER BY time", bounds)
    receipts = rows(db, "SELECT line,arrival,status,reason,accepted_id,raw FROM receipts "
                        "WHERE arrival>=? AND arrival<? ORDER BY arrival,line", bounds)
    quality = Counter(r["quality"] for r in ticks)
    counts = Counter(r["status"] for r in receipts)
    summary = dict(
        forecasts=score_forecasts(predictions, actuals, range(SPLIT, END, HOUR)),
        events=match_episodes(episodes, labels),
        telemetry=dict(ticks=dict(quality), heldout_seconds=END-SPLIT,
                       monitored_seconds=quality["fresh"]*STEP,
                       missing_current_slot=sum(r["age"] != 0 for r in ticks),
                       receipts=dict(counts)))
    return summary, dict(predictions=predictions, actuals=actuals, episodes=episodes, labels=labels,
                         ticks=ticks, receipts=receipts)
