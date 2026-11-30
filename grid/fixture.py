"""Create canonical JSONL; the release manifest pins each file independently."""
import hashlib
import json
import random
from datetime import datetime, timezone
from pathlib import Path

FROZEN = Path(__file__).resolve().parent.parent / "frozen"
CONTRACT = json.loads((FROZEN / "contract.json").read_text(encoding="utf-8"))


def stamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(value):
    if not isinstance(value, str):
        raise ValueError("invalid UTC timestamp")
    try:
        result = int(datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError("invalid UTC timestamp") from exc
    if stamp(result) != value:
        raise ValueError("noncanonical UTC timestamp")
    return result


START = epoch(CONTRACT["start"])
END = epoch(CONTRACT["end_exclusive"])
SPLIT = epoch(CONTRACT["heldout_start"])
STEP = CONTRACT["step_seconds"]
HOUR = CONTRACT["forecast_seconds"]
DAY = CONTRACT["season_seconds"]


def event_id(t, feeder="F19"):
    return feeder + ":" + datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%dT%H%MZ")


def encoded(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


FEEDERS = {"F19": "manifest.json", "F20": "f20-manifest.json"}


def locked(feeder="F19"):
    return json.loads((FROZEN / FEEDERS[feeder]).read_bytes())


def verified(path, manifest):
    data = path.read_bytes()
    if sha(data) != manifest["sha256"][path.name]:
        raise ValueError(f"frozen digest mismatch for {path.name}")
    return data


def check_contract(manifest):
    verified(FROZEN / "contract.json", manifest)


def fixture_rows(feeder="F19"):
    commercial = feeder == "F20"
    rng = random.Random(CONTRACT["seed"] + int(commercial))
    # Slot offsets from midnight on Jan 2. All ranges are half-open.
    events = [("V01", 96, 100, "low"), ("V02", 143, 146, "high"),
              ("V03", 288 + 182, 288 + 189, "high")]
    if commercial:
        events = [("V01", 59, 67, "low"), ("V02", 287, 295, "high"), ("V03", 503, 510, "high")]
        gaps = [(57, 66), (140, 144), (285, 301), (505, 509)]
    else:
        gaps = [(141, 148), (288+184, 288+189)]
    labels = [dict(label=name, start=stamp(SPLIT + a*STEP), end=stamp(SPLIT + b*STEP),
                   direction=side) for name, a, b, side in events]
    stream, actual = [], []
    for t in range(START, END, STEP):
        slot = (t - SPLIT) // STEP
        phase = ((t - START) // STEP) % 288
        if commercial:
            load = 300 + 240 * (84 <= phase < 216) + (144 - abs(phase - 144)) / 3
        else:
            load = 540 + 1.9 * (144 - abs(phase - 144))
        load = round(load + rng.randint(-12, 12) + 7 * ((t - START) // DAY), 1)
        voltage = 235 + rng.randint(-2, 2)
        for _, a, b, side in events:
            if a <= slot < b:
                voltage = 218 if side == "low" else 251
        if slot == 288 + 48:
            voltage = 247  # benign synthetic excursion outside the limit
        actual.append(dict(event_time=stamp(t), load_kw=load, voltage_v=voltage))
        if any(start <= slot < end for start, end in gaps):
            continue
        payload = dict(event_id=event_id(t, feeder), event_time=stamp(t), load_kw=load, voltage_v=voltage)
        delay = 900 if slot == 96 else 0
        if commercial and slot == 144:
            delay = 65 * 60
        delivery = dict(arrival_time=stamp(t+delay), reading=payload)
        stream.append(delivery)
        if slot == 63:
            stream.append(delivery.copy())
            stream.append(dict(arrival_time=stamp(t+60), reading=dict(payload, load_kw=load+42)))
        if slot == 64:
            stream.append(dict(arrival_time=stamp(t+1), reading={"load_kw": "broken"}))
    return {"stream.jsonl": stream, "actuals.jsonl": actual, "labels.jsonl": labels}


def generate(folder, feeder="F19"):
    files = fixture_rows(feeder)
    manifest = locked(feeder)
    check_contract(manifest)
    folder.mkdir(parents=True, exist_ok=True)
    for name, rows in files.items():
        data = b"".join(map(encoded, rows))
        if sha(data) != manifest["sha256"][name] or len(rows) != manifest["rows"][name]:
            raise ValueError(f"generator diverged from frozen {name}")
        path = folder / name
        if path.exists() and path.read_bytes() != data:
            raise ValueError(f"existing fixture differs at {path}; use a new directory")
        path.write_bytes(data)
