# Performance analysis (Phase 3)

How processed laps are turned into comparisons: track status, representative laps, corner
metrics, the time-gap trace and the theoretical best lap. All examples are from the 2026 British
GP (Silverstone qualifying, session 11322; race, session 11326).

```
processed session (Phase 2)
   │
   ▼  analysis/track_status.py     race control → SC / VSC / red / yellow periods
   ▼  analysis/session_analysis.py  status per lap and per section; representative laps
   ▼  analysis/corner_analysis.py   corner metrics per section per lap ──► section_feature table
   │
   ├─ analysis/lap_analysis.py      whole-lap metrics (on request)
   ├─ analysis/delta_analysis.py    time-gap trace between two laps (on request)
   └─ analysis/theoretical_lap.py   theoretical best lap per driver and session ideal lap
```

Corner metrics are computed once during ingestion and stored, in PostgreSQL (`section_feature`)
and Parquet. They form the dataset for the machine-learning phase. The other analyses are cheap
and computed when the API is called.

## 1. Track status and representative laps

OpenF1's race-control messages are converted into status periods:

| Status | Starts | Ends |
|---|---|---|
| `sc` | "SAFETY CAR DEPLOYED" | first track-wide GREEN / CLEAR after "SAFETY CAR IN THIS LAP" |
| `vsc` | "VSC DEPLOYED" | "VSC ENDING" |
| `red` | RED flag, or session "ABORTED" / "SUSPENDED" | next track-wide GREEN / CLEAR, or session "STARTED" / "RESUMED" |
| `yellow`, `double_yellow` | flag in **marshal sector** *n* | CLEAR in sector *n*, or track-wide CLEAR |

A session being aborted also ends any Safety Car or VSC period, and a restart or the end of the
session closes everything still open. Without this, the Italian GP race (Safety Car, then red flag
via "SESSION ABORTED", then restart) had every lap after lap 3 marked as Safety Car.

Track-wide periods affect every lap that overlaps them. Yellow flags are local, so a lap counts
as affected only if **the car was inside that marshal sector while the flag was shown**. Marshal
sector positions come from the MultiViewer circuit data, scaled to each lap's own distance. This
keeps race laps where a yellow was shown somewhere else on the circuit. A rule of "any yellow
during the lap" would have discarded them, although nothing slowed those drivers.

Each section also gets a status, so the machine-learning phase can drop only the affected
corners instead of whole laps.

A **representative lap** is valid (Phase 2 rules), green, and within **107%** of the driver's
best valid green lap. 107% mirrors the sporting regulations' qualifying cut-off, and it removes
cool-down and heavily compromised laps.

| Session | Laps | Valid | Representative | Track status of all laps |
|---|---|---|---|---|
| Qualifying | 309 | 101 | 94 | 282 green, 15 yellow, 12 unknown (no telemetry) |
| Race | 1,114 | 986 | 849 | 910 green, 116 SC, 59 VSC, 26 yellow |

## 2. Corner metrics

Each track section (Phase 2: from the speed maximum before a corner to the one after it) is
described by the metrics below. All distances are measured along the lap and interpolated
between samples.

| Metric | Definition |
|---|---|
| Apex | Slowest point within ±100 m of the corner's position on the lap, if it is a genuine speed dip (refined with a parabola through three samples). Otherwise, the corner's geometric position (see below). |
| `corner_type` | `braking` if the brake is applied before the apex; `lift` if throttle drops below 90% in the 200 m before it; else `flat` |
| Approach / entry / apex / exit / end speed | Maximum before the apex / 50 m before / at / 100 m after the apex / at the section end |
| `brake_to_apex_m` | Distance from the first brake application to the apex |
| `braking_time_s` | Time with the brake applied before the apex |
| `max_decel_ms2` | Largest deceleration in the section |
| `throttle_pickup_m` / `full_throttle_m` | Distance after the apex to 10% / 99% throttle |
| `exit_accel_ms2` | Mean acceleration from the apex to the exit point |
| `mean_throttle_pct`, `min_gear` | Time-weighted mean throttle; lowest gear |

**Why the apex is anchored to the corner position.** The first version used the minimum speed
in the whole section. That failed for corners taken flat out or while accelerating, such as
Abbey, Woodcote and Club: there the slowest point of the section is simply its start. 400 of
1,313 qualifying records had their "apex" at 0 m. Searching only near the corner itself, and
falling back to the corner's position when there is no dip (`has_speed_minimum = false`),
reduced this to 1. The resulting classification matches the circuit:

| Section | Type | Median apex speed |
|---|---|---|
| T1 Abbey, T2 Farm | flat | 301, 286 km/h |
| T3 Village, T4 The Loop | braking | 107, 84 km/h |
| T6 Brooklands, T7 Luffield | braking | 158, 110 km/h |
| T9 Copse | lift | 276 km/h |
| T10-T14 Maggotts–Becketts–Chapel | braking | 200 km/h |
| T15 Stowe, T16-T17 Vale | braking | 214, 103 km/h |
| T18 Club | flat | 207 km/h |

**Example (pole lap vs P2, Village, T3).** Antonelli lost 0.181 s to Leclerc. The data shows
braking starting 22 m earlier (137 m vs 114 m before the apex) and 10 km/h less entry speed. That
is an *observed difference*. It does not establish that braking later would have been faster,
because line, tyres and the car's balance are not visible in the data.

**Limitations.**
- At ~4 Hz, consecutive samples are 15–20 m apart at high speed. The parabola refinement
  recovers the true minimum of a smooth speed trace to within 0.5 km/h on synthetic data, but
  real brake points carry about ±10 m uncertainty.
- Brake data is binary, so braking intensity cannot be measured.

## 3. Time-gap trace

Two laps' samples fall at different places, and their integrated distances differ by a few
metres. Each lap is therefore mapped onto the session's **reference distance**, using the
section gates as anchors: the distance at which a lap crosses gate *k* maps exactly onto the
gate's reference distance, and distances in between are scaled linearly. The gap is then
`t_A(d) − t_B(d)` on a 5 m grid. Its final value equals the official lap-time difference by
construction (verified: −0.175 s for the pole lap vs P2).

The dashboard plots all telemetry against this aligned distance, so section boundaries line up
exactly between the two laps.

## 4. Theoretical best lap

| Estimate | Basis | Use |
|---|---|---|
| **Best sectors** | Official S1–S3 times, ms resolution | Primary theoretical best and session ideal lap |
| Best sections | ~13 corner sections, ±0.05 s boundary timing | Indicator of *where* time was left |

**Selection bias in the section-based estimate.** Taking the minimum of many noisy measurements
systematically selects favourable errors. Measured at Silverstone qualifying:

| | Best sectors | Best sections |
|---|---|---|
| Pole-sitter's potential | 0.056 s | 0.585 s |
| Session ideal lap vs pole | −0.097 s | −1.6 s |

Thirteen sections × about 0.05 s of timing error account for most of the section-based figure.
The dashboard therefore reports the sector-based value as the theoretical best, and labels the
section-based one as a noise-biased indicator.

Both are data-driven *potentials*, not achievable laps: the best S1 and the best S2 come from
different laps, and the car's state where they join (speed, tyre temperature) need not match.

## API

| Endpoint | Returns |
|---|---|
| `GET /sessions/{key}/laps/{driver}/{lap}/analysis` | Lap metrics and corner metrics for every section |
| `GET /sessions/{key}/compare?driver_a&lap_a&driver_b&lap_b` | Section deltas, official sector deltas, time-gap trace, corner metrics of both laps |
| `GET /sessions/{key}/theoretical-best` | Per driver: best lap, best sectors / sections, potential and where it comes from; session ideal lap |
| `GET /sessions/{key}/laps/{driver}/{lap}/telemetry` | Now also `distance_ref_m` (aligned distance) |

## 5. The 2026 dataset

Result of processing every 2026 qualifying session and race with available circuit data
(`uv run python scripts/season_summary.py --markdown`). *ML-ready* records are corner records
from representative laps run under green flags at that section; they form the dataset for
Phase 5.

| event | session | laps | valid | representative | corner_records | ml_ready_records |
|---|---|---:|---:|---:|---:|---:|
| Australian GP | Qualifying | 359 | 165 | 103 | 1,815 | 1,133 |
| Australian GP | Race | 1,002 | 887 | 804 | 9,757 | 8,844 |
| Chinese GP | Qualifying | 325 | 98 | 63 | 1,172 | 754 |
| Chinese GP | Race | 924 | 622 | 601 | 7,420 | 7,192 |
| Japanese GP | Qualifying | 324 | 126 | 90 | 1,890 | 1,350 |
| Japanese GP | Race | 1,108 | 838 | 745 | 12,560 | 11,165 |
| Miami GP | Qualifying | 324 | 124 | 100 | 868 | 700 |
| Miami GP | Race | 1,042 | 963 | 840 | 6,741 | 5,880 |
| Canadian GP | Qualifying | 456 | 274 | 130 | 2,192 | 1,040 |
| Canadian GP | Race | 1,212 | 1,109 | 969 | 8,872 | 7,752 |
| Monaco GP | Qualifying | 484 | 288 | 140 | 2,304 | 1,120 |
| Monaco GP | Race | 1,452 | 75 | 75 | 563 | 563 |
| Barcelona GP | Qualifying | 255 | 91 | 78 | 910 | 780 |
| Barcelona GP | Race | 1,241 | 1,115 | 1,030 | 11,150 | 10,300 |
| Austrian GP | Qualifying | 290 | 84 | 82 | 840 | 820 |
| Austrian GP | Race | 1,342 | 1,216 | 1,163 | 12,160 | 11,630 |
| British GP | Qualifying | 309 | 101 | 94 | 1,313 | 1,222 |
| British GP | Race | 1,114 | 986 | 849 | 12,816 | 11,035 |
| Belgian GP | Qualifying | 269 | 102 | 87 | 1,528 | 1,303 |
| Belgian GP | Race | 875 | 798 | 707 | 11,965 | 10,600 |
| Hungarian GP | Qualifying | 299 | 114 | 92 | 1,366 | 1,102 |
| Hungarian GP | Race | 1,432 | 104 | 104 | 1,226 | 1,226 |
| Dutch GP | Qualifying | 377 | 176 | 101 | 2,288 | 1,313 |
| Dutch GP | Race | 1,369 | 1,180 | 1,069 | 15,331 | 13,890 |
| Italian GP | Qualifying | 307 | 100 | 82 | 700 | 574 |
| Italian GP | Race | 1,055 | 830 | 767 | 5,807 | 5,366 |
| Azerbaijan GP | Qualifying | 373 | 255 | 106 | 3,825 | 1,590 |
| Azerbaijan GP | Race | 983 | 876 | 762 | 13,138 | 11,428 |
| Total | 28 sessions | 20,902 | 13,697 | 11,833 | 152,517 | 131,672 |

The Monaco and Hungarian races contribute few laps: positions are missing for most of the Monaco
race, and the Hungarian race's speed and position streams are out of sync (see
docs/01-telemetry-pipeline.md, section 7).
