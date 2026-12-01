"""Replay one receipt batch and its decision tick per SQLite transaction."""
import json
import math
import sqlite3
from pathlib import Path

from .fixture import (CONTRACT, DAY, END, HOUR, START, STEP, check_contract, encoded,
                      epoch, event_id, locked, sha, verified)

SCHEMA = """
CREATE TABLE IF NOT EXISTS progress (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), identity TEXT NOT NULL,
    next_tick INTEGER NOT NULL, cursor INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS observations (
    id TEXT PRIMARY KEY, event INTEGER UNIQUE NOT NULL, arrival INTEGER NOT NULL,
    load REAL NOT NULL, voltage REAL NOT NULL);
CREATE TABLE IF NOT EXISTS receipts (
    line INTEGER PRIMARY KEY, arrival INTEGER NOT NULL, raw TEXT NOT NULL,
    status TEXT NOT NULL, reason TEXT, accepted_id TEXT REFERENCES observations);
CREATE TABLE IF NOT EXISTS ticks (
    time INTEGER PRIMARY KEY, source TEXT REFERENCES observations,
    age INTEGER, quality TEXT NOT NULL, signal TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS predictions (
    issue INTEGER NOT NULL REFERENCES ticks, target INTEGER NOT NULL, method TEXT NOT NULL,
    source TEXT REFERENCES observations, value REAL, reason TEXT, PRIMARY KEY(issue,method));
CREATE TABLE IF NOT EXISTS transitions (
    episode INTEGER NOT NULL, action TEXT NOT NULL, time INTEGER NOT NULL REFERENCES ticks,
    direction TEXT NOT NULL, source TEXT NOT NULL REFERENCES observations, reason TEXT NOT NULL,
    PRIMARY KEY(episode,action));
"""


def connect(path, readonly=False):
    uri = Path(path).resolve().as_uri() + ("?mode=ro" if readonly else "?mode=rwc")
    db = sqlite3.connect(uri, uri=True, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def deliveries(data):
    result = []
    for line, raw in enumerate(data.splitlines(), 1):
        envelope = json.loads(raw)
        result.append((epoch(envelope["arrival_time"]), line, envelope.get("reading")))
    return sorted(result, key=lambda item: item[:2])


def validate(reading, arrival, feeder="F19"):
    if not isinstance(reading, dict) or set(reading) != {"event_id","event_time","load_kw","voltage_v"}:
        raise ValueError("invalid reading fields")
    t = epoch(reading["event_time"])
    if not START <= t < END or (t - START) % STEP:
        raise ValueError("event outside fixture lattice")
    if t > arrival:
        raise ValueError("event after receipt")
    if event_id(t, feeder) != reading["event_id"]:
        raise ValueError("event ID mismatch")
    for field, maximum in (("load_kw", 10000), ("voltage_v", 500)):
        value = reading[field]
        if type(value) not in (int, float) or not 0 <= value <= maximum or not math.isfinite(value):
            raise ValueError(f"invalid {field}")
    return (reading["event_id"], t, arrival, reading["load_kw"], reading["voltage_v"])


def ingest(db, delivery, feeder="F19"):
    arrival, line, reading = delivery
    source = reason = None
    try:
        row = validate(reading, arrival, feeder)
    except ValueError as exc:
        status, reason = "invalid", str(exc)
    else:
        prior = db.execute("SELECT * FROM observations WHERE id=?", (row[0],)).fetchone()
        if prior is None:
            db.execute("INSERT INTO observations VALUES(?,?,?,?,?)", row)
            status = "late" if arrival > row[1] else "accepted"
            source = row[0]
        elif (prior["event"], prior["load"], prior["voltage"]) == (row[1], row[3], row[4]):
            status, source = "duplicate", row[0]
        else:
            status, reason, source = "conflict", "payload differs from first valid receipt", row[0]
    db.execute("INSERT INTO receipts VALUES(?,?,?,?,?,?)",
               (line, arrival, json.dumps(reading, sort_keys=True), status, reason, source))


def latest(db, t):
    return db.execute("SELECT * FROM observations WHERE event<=? AND arrival<=? "
                      "ORDER BY event DESC LIMIT 1", (t,t)).fetchone()


def forecast(db, t, sample, quality):
    target = t + HOUR
    seasonal = db.execute("SELECT * FROM observations WHERE event=? AND event<=? AND arrival<=?",
                          (target-DAY, t, t)).fetchone()
    persistence_reason = None if quality == "fresh" else quality + " telemetry"
    seasonal_reason = None if seasonal else "lag unavailable at issue"
    for method, obs, reason in (("persistence", sample, persistence_reason),
                                ("daily", seasonal, seasonal_reason)):
        db.execute("INSERT INTO predictions VALUES(?,?,?,?,?,?)",
                   (t, target, method, obs["id"] if obs else None,
                    None if reason else obs["load"], reason))


def detect(db, t, sample, signal):
    if signal == "unknown":
        return
    last = db.execute("SELECT * FROM transitions ORDER BY time DESC, episode DESC LIMIT 1").fetchone()
    active = last if last and last["action"] == "open" else None
    if active and active["direction"] == signal:
        return
    v = sample["voltage"]
    if active:
        reason = f"{v:g} V within limits" if signal == "normal" else f"{v:g} V crossed to {signal}"
        db.execute("INSERT INTO transitions VALUES(?,?,?,?,?,?)",
                   (active["episode"], "end", t, active["direction"], sample["id"], reason))
    if signal != "normal":
        comparison = f"below {CONTRACT['low_v']}" if signal == "low" else f"above {CONTRACT['high_v']}"
        db.execute("INSERT INTO transitions VALUES(?,?,?,?,?,?)",
                   (t, "open", t, signal, sample["id"], f"{v:g} V {comparison} V"))


def decide(db, t):
    sample = latest(db, t)
    age = t - sample["event"] if sample else None
    quality, signal = "missing", "unknown"
    if age is not None:
        quality = "fresh" if age <= CONTRACT["fresh_seconds_inclusive"] else "stale"
        if quality == "fresh":
            v = sample["voltage"]
            signal = "low" if v < CONTRACT["low_v"] else "high" if v > CONTRACT["high_v"] else "normal"
    db.execute("INSERT INTO ticks VALUES(?,?,?,?,?)",
               (t, sample["id"] if sample else None, age, quality, signal))
    detect(db, t, sample, signal)
    if t % HOUR == 0:
        forecast(db, t, sample, quality)


def replay(db, folder, before_commit=None, until=END, *, feeder="F19"):
    manifest = locked(feeder)
    check_contract(manifest)
    records = deliveries(verified(folder / "stream.jsonl", manifest))
    identity = sha(encoded(manifest))
    db.executescript(SCHEMA)
    with db:
        db.execute("INSERT OR IGNORE INTO progress VALUES(1,?,?,0)", (identity, START))
    while True:
        with db:
            db.execute("BEGIN IMMEDIATE")
            state = db.execute("SELECT * FROM progress").fetchone()
            if state["identity"] != identity:
                raise ValueError("checkpoint belongs to a different frozen release")
            t, cursor = state["next_tick"], state["cursor"]
            if t >= min(until, END):
                return
            while cursor < len(records) and records[cursor][0] <= t:
                ingest(db, records[cursor], feeder)
                cursor += 1
            decide(db, t)
            db.execute("UPDATE progress SET next_tick=?,cursor=?", (t+STEP, cursor))
            if before_commit:
                before_commit(t)
