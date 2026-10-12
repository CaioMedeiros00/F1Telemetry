# Telemetry processing pipeline (Phase 2)

How raw OpenF1 data becomes analysable lap and section data, and the measurements that justify
each step. All figures below were measured on 2026 British GP data (Silverstone, qualifying
session 11322 and race session 11326).

```
OpenF1 API ──► disk cache (data/cache/openf1, raw JSON)
   │
   ▼  ingestion/openf1_source.py — OpenF1 fields → canonical schema
car data + location + laps + stints + circuit (MultiViewer)
   │
   ▼  telemetry/validator.py   report problems, never modify data
   ▼  telemetry/cleaner.py     repair problems, count every repair
   ▼  telemetry/synchroniser.py  position onto the car-data timeline
   ▼  telemetry/segmentation.py  lap windows (start/finish-line crossing), time & distance
   ▼  telemetry/processor.py     lap classification (valid / invalid + reason)
   ▼  telemetry/track.py         track sections (once per circuit), section timing
   │
   ├──► Parquet: data/processed/<season>/<session>/{samples,laps,section_times}.parquet
   └──► PostgreSQL: circuit, corner, meeting, session, driver, lap, track_section
```

The pipeline core (`process_session`) is a pure function: DataFrames in, DataFrames out. It has
no network, file or database access, so it can be tested against synthetic data whose correct
answer is known (`backend/tests/synthetic.py`).

## 1. Canonical data model

Defined in `backend/app/telemetry/schema.py`. Every source is converted to these columns and
units, so the pipeline does not depend on OpenF1. CSV/Parquet files with common alternative
column names (`Speed`, `nGear`, `Timestamp`, ...) are mapped automatically
(`telemetry/loader.py`).

| Column | Unit | Valid range | Between samples |
|---|---|---|---|
| `date` | UTC | — | — |
| `driver_number` | — | 1–99 | — |
| `speed_kmh` | km/h | 0–400 | linear |
| `throttle_pct` | % | 0–100 | linear |
| `brake` | 0–1 | 0–1 | hold previous |
| `gear` | — | 0–8 | hold previous |
| `rpm` | rpm | 0–20,000 | linear |
| `x`, `y`, `z` | dm | — | linear |
| `lap_number` | — | ≥ 1 | — |
| `time_s` | s since lap start | ≥ 0 | linear |
| `distance_m` | m since lap start | ≥ 0 | linear |

## 2. Data quality findings and cleaning rules

| Finding (measured) | Rule |
|---|---|
| `throttle` and `brake` take the value **104** together (6,831 of 18,690 rows for one car), almost always with speed 0 in the garage | OpenF1 sentinel → treated as missing |
| `brake` is binary (0 / 100) | scaled to 0 / 1; no brake-pressure analysis is possible |
| `drs` is null for the entire 2026 season (DRS abolished) | column dropped |
| Real braking reaches about −40 m/s² (≈4 g); only one sample exceeded 60 m/s² | an isolated jump of more than 70 m/s² in and out is a sensor spike → removed |
| Gear 0 at > 50 km/h (47 samples for one car) | gear-shift glitch → previous gear |
| Sampling: median 0.24 s, p99 0.52 s, occasional ~1.1 s gaps | gaps of up to 4 samples (~1 s) are filled; longer ones are left missing |

The validator reports, the cleaner repairs, and every repair is counted (`cleaning_log`, shown
by the ingestion script). For the full qualifying session: 132 out-of-range gears, 410
neutral-at-speed glitches and 177 filled values. Valid laps contain **no** missing throttle or
brake values.

## 3. Synchronisation

Car data and position are two independent ~4 Hz streams. Car data is the master timeline;
`x/y/z` are linearly interpolated onto it, but only between position samples ≤ 1 s apart.

The coordinate system was verified: OpenF1 `location` and the MultiViewer circuit outline share
the same frame, in decimetres (Silverstone outline = 58,346 units → 5,835 m; official length
5,891 m).

## 4. Lap segmentation: start/finish-line crossing

OpenF1's `laps.date_start` is approximate. Car positions at `date_start` vary by about 15 m
between laps (≈0.2 s). Laps are therefore started at the **geometric crossing of the
start/finish line**, a gate defined by the outline's first point and direction, with the
crossing time interpolated between samples. The lap end is `start + official lap time`, so lap
durations always equal official timing.

Validation against official lap times (5 push laps, car #1), comparing consecutive lap-start
intervals with the official lap duration:

| Method | Mean absolute error | Max |
|---|---|---|
| OpenF1 `date_start` | 0.134 s | 0.229 s |
| Line crossing (this project) | **0.044 s** | 0.106 s |

On synthetic data with a deliberate 0.2 s `date_start` error, the crossing recovers every lap
start to within 10 ms.

**Implication for the analysis:** timing points carry an uncertainty of about ±0.05 s. Corner
or section differences below about 0.05 s should not be treated as meaningful. This threshold
feeds into opportunity detection (Phase 6).

Two OpenF1 quirks had to be handled:

* **Pit-out laps:** `date_start` is the pit exit, but `lap_duration` is counted from the
  previous line crossing. The lap window is therefore capped at the next lap's start.
* **In-laps:** a lap is an in-lap if the next lap is a pit-out lap. The `pit` endpoint's
  `lap_number` turned out to be the pit-*out* lap.

Distance is the integral of speed over time. The session's median lap distance (5,830.5 m)
agrees with the circuit outline (5,834.6 m) to within 0.1%.

## 5. Lap classification

Every lap gets `is_valid` and, if invalid, the first matching reason:

| Reason | Rule |
|---|---|
| `no_lap_time` | no official lap time |
| `pit_out_lap` / `pit_in_lap` | starts / ends in the pit lane |
| `no_telemetry` | fewer than 10 samples |
| `imprecise_start` | no line crossing found (e.g. lap 1 of a race, starting from the grid) |
| `telemetry_gap` | a gap longer than 2 s inside the lap |
| `distance_mismatch` | lap distance more than 1.5% from the session's typical distance |

The 1.5% threshold comes from the measured distribution: on-track laps deviate between −0.5% and
+1.1%, pit-lane laps between −1.7% and −3.2%. It catches in-laps that the pit-out rule cannot,
namely a driver's final run of a session, which has no following lap. Before this rule, 9% of
"valid" qualifying laps were really pit-lane laps; afterwards there were none.

The 2 s gap threshold is deliberately looser than the 1 s validator warning. Isolated ~1.1 s
gaps occur on clean push laps (the maximum on valid laps was 1.16 s), and rejecting those laps
would discard good data.

Result: qualifying 309 laps → 101 valid; race 1,114 laps → 986 valid.

## 6. Track sections

A lap is split into **one section per corner or corner complex**:

1. Corners closer than 150 m along the circuit form one complex (e.g. `T10-T14`,
   Maggotts–Becketts–Chapel). Grouping uses the MultiViewer corner distances, so it depends
   only on the circuit layout. An earlier version projected the corners onto the reference lap
   instead; borderline gaps (146 m, 150 m) then grouped differently depending on which lap was
   the reference, which is unacceptable for a reproducible method.
2. The boundary between two groups is the point of **maximum speed** between them on the
   session's fastest valid lap: the end of acceleration and the start of braking. Each section
   is therefore braking zone → corner → exit acceleration.
3. Boundaries are stored as physical gates (`track_section` table). They are defined once per
   circuit and season and reused by every later session, so all sessions are split
   identically.

Section times are gate-crossing times on each lap and partition the lap: on every lap where all
gates were found, they sum to the official lap time with an error below 10⁻⁶ s. Gates were
found on 101/101 valid qualifying laps and 985/986 valid race laps. A missing gate leaves that
section's time empty rather than estimating it.

Silverstone sections: T1, T2, T3, T4, T5, T6, T7, T8, T9, T10-T14, T15, T16-T17, T18.

## Known limitations (to address later or acknowledge in the report)

* **Track status:** laps under Safety Car, VSC or yellow flags are not yet excluded. OpenF1
  `race_control` provides these events, and they matter for race laps. This is planned for the
  "representative lap" selection in Phase 3.
* **Slow laps:** cool-down and other slow on-track laps are valid by the rules above but are not
  push laps. Phase 3 will separate representative laps (e.g. within 107% of the driver's best).
* **Position data:** gives no lateral position on the track, so racing lines cannot be compared.
* **Sampling:** at ~4 Hz, minimum (apex) speeds and brake points are only approximate, with
  ±10–20 m uncertainty at high speed.

## 7. Findings from processing the full 2026 season

Running the pipeline on every 2026 qualifying session and race (30 sessions, 15 events)
exposed defects in the source data that one circuit did not. Each one was diagnosed, fixed or
detected, and covered by a test (`backend/tests/test_robustness.py`).

| Finding | Evidence | Response |
|---|---|---|
| The circuit outline does not always start at the timing line | Red Bull Ring: every crossing ~2.1 s (~170 m) after `date_start` | **Line calibration.** If crossings at the outline start disagree with `date_start` by more than 0.5 s, the line is placed at the median car position at `date_start` over all laps, snapped onto the outline. The line is stored with the circuit's sections and reused by later sessions. |
| The offset between the timing and position clocks can **jump** during a session | Hungarian GP race: −0.5 s for laps 2–7, +2.8 s from lap 16 | Laps are matched to crossings around `date_start` + a **local offset**: the rolling median over 9 surrounding laps of each lap's nearest-crossing offset. Races reuse the line established in qualifying instead of recalibrating on their own clock. |
| Speed and position streams **scrambled** relative to each other | Hungarian GP race, from ~1 h in: best alignment between the two streams jumps between −8 and +8 s | New per-lap check: median \|reported speed − speed from position changes\|. Consistent data stays below ~45 km/h (p99); Hungary's was ~174 km/h. Laps above 80 km/h are invalid (`stream_mismatch`). |
| Faulty speed data for individual drivers over runs of laps | Chinese GP race: laps at normal pace (~99 s) integrating to +14…+25% distance (e.g. car 10, laps 21–24) | Caught by the existing 1.5% distance rule (`distance_mismatch`, now labelled "pit lane / data fault"). |
| Position data outages | Monaco GP race: 37 min without positions for car #1 | No line crossings, so laps are `imprecise_start` and excluded. |
| Red flag announced only as "SESSION ABORTED" | Italian GP race: Safety Car on lap 3, race aborted, restarted with no "SAFETY CAR IN THIS LAP" message, so every later lap was marked SC | Session-status messages now end SC/VSC periods and open or close red-flag periods (see docs/02-analysis.md). |
| No circuit data for new venues | MultiViewer has no layout for Madring (Spanish GP) or Sepang (Kuala Lumpur), in any year | These 4 sessions are excluded; the dataset covers 28 sessions (qualifying and race) at 14 circuits. |

These findings support a central point of the project: public telemetry needs systematic
validation before it can support performance conclusions. Silent use of the raw feed would have
produced wrong lap distances, false Safety Car laps and misplaced corner boundaries.
