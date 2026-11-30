# Local verification record

**Result.** All local MVP acceptance criteria passed on 2026-11-29. The frozen-input commit was `83123ee`. The clean checkout used implementation commit `e61527f`. This note records the results of running that revision.

| Acceptance check | Observed evidence |
|---|---|
| Clean checkout | A new local Git clone regenerated all three fixture files, verified their SHA-256 hashes, replayed 855 receipts, scored the database and generated the HTML report. All four CLI commands exited 0. |
| Offline tests | `python -m unittest discover -v` ran 10 tests in 2.919 seconds in the clean clone, exit 0. No package installation step. |
| Causal inputs | An independent review checked eligible event and receipt times, source identity and age for all 864 ticks, then inspected source selection and forecast values for all 144 method attempts. Boundary tests covered exact equality and a receipt one second after cutoff. |
| Duplicate and quarantine behavior | A tied conflict preserved the first accepted reading. An exact redelivery preserved canonical observations, tick snapshots, forecasts and transitions. Receipt evidence retained the extra delivery. |
| Failure recovery | The test terminated a child replay with exit code 71 just before a tick committed. Checkpoint, receipts and dependent decisions rolled back together. Resumed and repeated runs matched all six uninterrupted tables. SQLite integrity and foreign-key checks passed. |
| Forecast and episode arithmetic | Separate raw-record recomputation reproduced both pairs of MAE/RMSE values, 46 common targets, 2 matched events, 1 missed event, 1 unmatched alert, delays of 300 and 0 seconds, and 170,400 monitored seconds. |
| Shipped evidence | Comparing clean and shipped SQLite tables in both directions found identical row sets. Counts were 852 observations, 855 receipts, 864 ticks, 144 prediction attempts, 6 transitions and 1 progress row. The recomputed JSON matched the shipped metrics. The regenerated report matched the saved HTML byte for byte. |
| Operator view | The standalone report opened from disk in a headless browser. Visual inspection covered the final telemetry status and gap summary. Its expandable ledgers identify forecast sources, receipt times, rejected payloads, episode openings and recovery. |

**Environment.** Windows, Python 3.13.7, SQLite 3.50.4. The local checks exercised the same test and replay commands listed in the workflow file. Hosted CI status is unverified. No remote publication or deployment was performed.

**Effort.** Planned milestone estimates were 1 + 3 + 3 + 2 + 2 = 11 hours. Observed elapsed time from preflight through clean-checkout verification was approximately **9 minutes**, from about 06:35 to 06:44 UTC on 2026-11-29. That is session wall time with overlapping independent review. Human engineering hours and per-milestone active labor were not measured.

**Boundary.** The input contract trusts the frozen delivery envelope and its parseable UTC clock. Invalid reading fields and conflicting payloads are quarantined. Changes to the pinned stream or evaluation files fail digest verification. All conclusions apply to this single synthetic fixture.
