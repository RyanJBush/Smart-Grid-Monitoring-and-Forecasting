# Smart Grid Monitoring & Forecasting

**AI/ML portfolio · Project 19.** Replay three days of synthetic five-minute readings from two feeders: F19 (seed 19019), the original release, and F20 (seed 19020), a daytime commercial feeder added in the [v2 protocol](frozen/fleet-v2.md). An operator can inspect one hour-ahead load forecasts, the source readings available at issue time, telemetry gaps, and voltage episodes from detection through recovery. The demo runs locally and has no connection to a utility, device, or control system.

[Open the saved operator report](evidence/report.html) · [Metrics JSON](evidence/summary.json) · [SQLite decision ledger](evidence/replay.sqlite)

## Two-feeder replay

F19 has a gradual midday load peak. F20 adds a daytime commercial operating block, longer telemetry gaps and a noon reading delayed by 65 minutes. Each feeder has its own observations, forecasts, input references, event IDs and checkpoint. Reopening a ledger with the other feeder's verified fixture fails the identity check.

| Feeder | Method | Issued and scorable / 48 | Common targets | MAE kW | RMSE kW |
|---|---|---:|---:|---:|---:|
| F19 | daily | 47/48 | 46 | 10.13 | 12.12 |
| F19 | persistence | 47/48 | 46 | 23.10 | 25.36 |
| F20 | daily | 47/48 | 43 | 11.28 | 13.41 |
| F20 | persistence | 44/48 | 43 | 30.59 | 72.93 |

Both feeders detected two of three held-out voltage events and each had one unmatched opening. F20 recorded 26 stale ticks. Its first low event opened 35 minutes after onset, at the first eligible reading, and closed at the next normal reading. Its second event fell inside a gap. On F20, the late Jan 2 noon reading supplied the next day's 11:00 daily forecast. A checkpoint/restart test compared the earlier noon forecasts and their joined input rows before and after the receipt. Both rows remained identical.

The [v2 protocol](frozen/fleet-v2.md) fixes the input conditions, scoring and event matching. The [F20 aggregate evidence](evidence/f20-summary.json) complements the original F19 release. Run the four commands for each feeder, giving each its own directory. For example:

```shell
python -m grid generate --feeder F20 --fixture run/F20/fixture
python -m grid replay --feeder F20 --fixture run/F20/fixture --db run/F20/replay.sqlite
python -m grid score --feeder F20 --fixture run/F20/fixture --db run/F20/replay.sqlite
python -m grid report --feeder F20 --fixture run/F20/fixture --db run/F20/replay.sqlite --out run/F20/report.html
python -m unittest discover -v
```

Use F19 in the same commands to reproduce the original result. Timing and load profiles here are simulated.

## Run it

Use a local checkout, open a shell in the directory containing this README, and run these commands. Python 3.13 with its standard-library SQLite module is sufficient. There are no packages to install, API keys, or services to configure.

```sh
python -m grid generate
python -m grid replay
python -m grid score
python -m grid report
python -m unittest discover -v
```

Open `run/report.html` in a browser. On Windows PowerShell, run `Start-Process .\run\report.html`. Opening the saved report under `evidence/` skips generation and replay entirely. Both reports contain their styles, chart and expandable decision tables in one file.

`generate` verifies the pinned fixture hashes and writes `run/fixture/`. `replay` creates or resumes `run/replay.sqlite`. Run the same command after an interruption or after completion. To run a second clean replay without disturbing the first, use `python -m grid replay --db run/second.sqlite`. The commands accept `--fixture` and the readers accept `--db`. For example, to independently read the shipped ledger after generating the fixture, run:

```sh
python -m grid score --db evidence/replay.sqlite
python -m grid report --db evidence/replay.sqlite --out run/from-evidence.html
python -m unittest -v tests.test_release.FrozenRelease.test_process_death_rollback_resume_and_repeat
```

## Walk through two decisions

1. **Start at Telemetry.** At the final simulated tick, Jan 3 at 23:55 UTC, F19 reported 566.9 kW and 235 V with zero telemetry age. During the Jan 2 midday gap, the last reading was at 11:40. The first two missing slots could carry that sample. At 11:55 its 15-minute age exceeded the 10-minute limit. Current telemetry returned at 12:20. The report lists all three gaps and exposes the rejected payloads and receipt times.
2. **Open the Jan 2 08:00 forecast.** The 08:00 sample had yet to arrive. Persistence used `F19:20250102T0755Z`, the 07:55 sample, to predict **722.5 kW** for 09:00. Daily seasonal used the previous day's 09:00 sample to predict **748.2 kW**. The clean 09:00 actual was **741.2 kW**. The missing 08:00 sample arrived at 08:15 with **734.4 kW**. It appears in the receipt audit and later supplied the Jan 3 07:00 seasonal forecast for 08:00. The original issue retains its original inputs.
3. **Follow voltage through a gap.** On Jan 3 at 15:10, `F19:20250103T1510Z` measured **251 V**, above the 245 V upper limit. The 15:15 sample confirmed the high voltage. Telemetry then stopped. The episode stayed open through the stale interval until `F19:20250103T1545Z` measured **234 V**. That reading established recovery at 15:45. The precise physical recovery time inside the gap is unknown.

## Architecture and input contracts

```text
frozen contract + seed ── generate ─┬─ stream.jsonl ── arrival clock ── SQLite
                                   │                                │
                                   └─ actuals.jsonl + labels.jsonl ─┴─ score / report
```

- **Provenance.** All 864 underlying observations and all three event labels are generated locally. The load profile has a repeating daily shape, a small daily offset and seeded noise. Voltage has a narrow nominal range, injected events and a short benign excursion. Stream construction removes 12 readings, delays one, and adds three receipts (an exact repeat, a conflicting value and a malformed payload). The clean evaluation files retain the original observations and independent event annotations. This bullet describes F19 (seed 19019), the original fixture. F20 (seed 19020) is a second fixture described in [frozen/fleet-v2.md](frozen/fleet-v2.md); its hashes are in [frozen/f20-manifest.json](frozen/f20-manifest.json).
- **Freeze.** The first local commit, `83123ee`, pins the generator, fixture hashes and rules before replay. The window starts Jan 1, 2025 at 00:00 UTC. Jan 1 supplies history. Held-out forecast **targets** and alert **openings** fall in Jan 2 00:00 through Jan 4 00:00 UTC, end exclusive. The first held-out forecast therefore issues Jan 1 at 23:00. The last forecast produced by the full replay targets Jan 4 00:00 and is outside evaluation. [Contract](frozen/contract.json) · [Fixture manifest](frozen/manifest.json)
- **Clocks and identity.** Canonical UTC envelopes contain a receipt timestamp and a payload. Valid payloads have a stable feeder-and-slot ID, an on-cadence event timestamp, numeric load in [0, 10000] kW and voltage in [0, 500] V. These broad ingestion bounds allow valid voltage excursions through to the detector. An event later than its receipt is invalid. Replay sorts envelopes by arrival, then original one-based line number. At each five-minute tick it consumes all arrivals at or before the tick, then decides. Every source query also enforces event and arrival time at or before issue, including equality.
- **Acceptance and quality.** First valid payload per slot wins. Equal payloads with the same ID are audited as duplicates even on redelivery at a different time. Conflicts and invalid payloads are retained in `receipts` with their raw contents and reason. A valid first receipt after event time is late. A late older reading can become a seasonal source later. The latest eligible sample is usable through age 600 seconds inclusive. A missing current slot, stale telemetry, and absence of any eligible history are distinguishable. Decisions have no interpolated inputs. Transport envelope times are trusted in this pinned fixture. An unreadable or altered fixture fails verification before replay.
- **Decision journal.** SQLite stores canonical observations, receipt outcomes, tick snapshots, forecast attempts, and append-only alert transitions. Each tick acquires a write transaction, reads its checkpoint, ingests the batch, appends decisions and advances the next-tick timestamp and arrival cursor before committing. Reads and inserts use stable keys. Reopening the same database resumes at the first uncommitted tick. A digest binds progress to the manifest. Episode ends are separate rows linked to their opening timestamp. Evaluation opens the database read-only and requires a completed checkpoint. Replay reads only the contract, manifest and stream.
- **Baseline rules.** Persistence copies the most recent usable load at issue. Daily seasonal naïve copies the exact reading at target time minus 24 hours if it had arrived by issue. It uses the age of the historical slot only for alignment; the current telemetry freshness cap applies to persistence. Each attempted forecast saves issue, target, method, source ID when available, predicted kW or an unavailability reason. Joining the source ID to the canonical observation gives its event and first receipt times.
- **Voltage episodes.** A fresh voltage strictly below 225 V or above 245 V opens a directional episode. Equality is normal. Repeated same-direction ticks share the episode. Unknown ticks hold its state. A fresh normal reading ends the episode, and a direct reversal ends the prior one and opens the opposite direction at the same tick. These are fixture limits for a nominal 235 V signal. Each usable held-out tick contributes the following five-minute interval to monitored time, including carried readings. This measures decision coverage.

## Frozen results

Both methods have 47/48 issue coverage and 47/48 individually scorable coverage. Every held-out target has clean truth. MAE is the mean absolute forecast error in kW. RMSE is the square root of mean squared error in kW. Both are calculated on exactly the **46 common targets**.

| Method | Issued | Scorable | Paired | MAE (kW) | RMSE (kW) | Issue exclusion |
|---|---:|---:|---:|---:|---:|---|
| Persistence | 47/48 | 47/48 | 46/48 | 23.10 | 25.36 | Stale telemetry at Jan 2 12:00 |
| Daily seasonal naïve | 47/48 | 47/48 | 46/48 | 10.13 | 12.12 | Previous-day noon slot missing at Jan 3 11:00 issue |

The issue exclusions occur on different targets. Each method therefore loses one further individually scorable case in the paired comparison. The daily method benefits from the repeating shape in this synthetic generator.

For event scoring, process openings chronologically. Match each to the earliest unused label of the same direction with `label.start <= opening < label.end`, breaking label ties by ID. Each side participates in at most one match. Delay is opening time minus label onset. A sustained open episode does not claim additional labels.

| Label or unmatched opening | Held-out outcome |
|---|---|
| V01 · low · Jan 2 08:00 | Detected at 08:05, delay 5 min. Returned within limits at 08:20. |
| V02 · high · Jan 2 11:55 | Missed. The full labeled interval fell within the telemetry gap. |
| V03 · high · Jan 3 15:10 | Detected at onset, delay 0 min. Recovery observed at 15:45. |
| Jan 3 04:00 · high | Unmatched. The synthetic benign excursion crossed the detector limit for one slot. |

**2/3 labels detected, 1 missed, 1 unmatched opening.** Monitored time was **2,840/2,880 minutes** (568/576 ticks). Eight ticks were stale. Thirteen ticks lacked a current-slot reading, including five where a carried sample was still usable.

Held-out receipt counts were 563 on-time accepts, 1 late accept, 1 exact duplicate, 1 conflicting duplicate, and 1 malformed payload. Across the full run, 855 receipts yielded 852 canonical readings, 864 tick decisions, 144 method attempts and 3 voltage episodes. Quality dispositions have their own counts and never count as voltage detections.

## Verification and scope

The test suite exercises equality cutoffs, late receipt and source selection, validation, conflict ordering, duplicates, stale inputs, strict voltage boundaries, reversal, recovery, and one-to-one matching. A hand-worked forecast fixture gives paired errors of +3 and −4 kW for one method, and −1 and +2 kW for the other. Separate integration checks reconcile forecast error against saved rows and clean observations.

The restart test kills a child process with exit code 71 **after checkpoint update and before commit** on a batch containing both a forecast and an alert opening. It checks the rollback boundary, resumes, compares all six normalized tables to an uninterrupted run and repeats the completed run. It also checks SQLite integrity and foreign keys. The offline CI commands are included in the repository. Verification reported here comes from local runs.

The prototype models delivery faults in one small, replayable local stream. The generator deliberately includes a repeating load pattern, few voltage events and complete evaluation truth. Results describe this fixture and do not estimate accuracy or safety on a real feeder.

## Reuse review

The historical PJM project exposes `python -m eia930` for CSV backtests and a scheduled lag-source baseline. Its MIT license was inspected at revision `260e8ae`. Project 19 adopts the scheduled-target comparison concept and adds an observed arrival clock. [PJM source](https://github.com/RyanJBush/PJM-Energy-Demand-Forecasting/tree/260e8aefae8689bd6ce1546ff4410ef83e12c55c)

The sensor project exposes `python run_heldout.py`, a per-reading detector interface and frozen evidence. Its tracked tree at `e4d4cac` contained no license file. Project 19 independently implements its own fixture, thresholds, detector and episode journal. No upstream source, data, models or frozen evidence were copied into this project. [Sensor source](https://github.com/RyanJBush/Smart-Grid-Sensor-Anomaly-Detection/tree/e4d4cac02b9f573a289f126e78d0f2f3032f4cfe)

## Effort

The milestone estimates were 1 hour for preflight, 3 for fixture and replay, 3 for decisions and report, 2 for evaluation, and 2 for handoff. Total estimated effort was **11 hours**, against the 30-hour cap. Observed execution and the local verification environment are recorded in [the verification note](evidence/verification.md).
