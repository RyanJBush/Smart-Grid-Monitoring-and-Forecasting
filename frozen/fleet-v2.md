# Two-feeder protocol v2

F19 retains its v1 fixture, seed and decisions. F20 uses the same clock, five-minute cadence, event matcher, hourly targets, validation, freshness, daily lag and forecast metrics. It runs in its own SQLite ledger.

F20 is a simulated daytime commercial feeder with a 07:00–18:00 operating block, a smaller daily peak and seed 19020. Voltage labels use held-out five-minute slots [59,67), [287,295) and [503,510). Gaps use slots [57,66), [140,144), [285,301) and [505,509). The first-day noon observation at slot 144 arrives 65 minutes late. Compare each method's issued and scorable forecasts against all scheduled targets and compare error on the within-feeder intersection. Report each feeder separately.

Before the delayed receipt, capture the noon issue, both forecasts and the source observations they reference. After reopening the ledger and replaying the rest, compare those rows exactly. The subsequent day's 11:00 seasonal decision may use the delayed noon reading. Record event detection, misses and recovery from the append-only transitions. No model tuning.
