# Design decisions log

Approved decisions for the project. Each entry records the choice, the reason, the alternatives
considered and the known limitations, so it can feed directly into the report's design chapter.

## D1 — Python for all components, Plotly Dash for the dashboard

- **Choice:** FastAPI backend and a Plotly Dash dashboard. The dashboard calls the API over HTTP
  and contains no analytical logic.
- **Why:** a single language across the whole system; Dash is built on Plotly and supports
  linked interactions (e.g. click a corner on the track map → update the telemetry charts).
- **Alternatives:** React + TypeScript (more polished UI, but it breaks the all-Python
  requirement); Streamlit (faster to build, but it re-runs the whole script on every interaction
  and offers little control over cross-filtering).
- **Limitations:** less visual freedom than a bespoke frontend; long traces must be downsampled
  for display.

## D2 — OpenF1 as the data source

- **Choice:** OpenF1 REST API (`https://api.openf1.org/v1`). Historical data (2023 onwards) is
  free and needs no authentication.
- **Why:** open, documented and covers the 2026 season. Corner metadata is available through
  the MultiViewer circuit endpoint, linked from each meeting's `circuit_info_url`.
- **Alternatives:** FastF1 (a richer Python library, but an extra abstraction layer over the
  same underlying feed); the F1 game's UDP telemetry (not real-world data).
- **Ingestion contract:** raw API responses are cached locally, then converted to a canonical
  telemetry format (Parquet). Only `ingestion/` knows about OpenF1, so the analysis pipeline is
  independent of the source and also accepts CSV.

### Verified properties of the data (2026-10-08)

| Property | Observation | Consequence |
|---|---|---|
| `car_data`, `location` sample rate | ~3.7 Hz (≈ 25 m between samples at 330 km/h) | Brake points and apexes carry ±10–20 m uncertainty; use interpolation and aggregate over many laps |
| `brake` | binary: `0` or `100` | No brake-pressure analysis; deceleration (from speed) used as a proxy |
| `drs` | `null` throughout 2026 data (DRS was removed under the 2026 rules) | Field treated as optional |
| Distance along the lap | not provided | Computed by integrating speed over time, normalised to a reference lap length |
| `location` x/y/z | arbitrary origin, unspecified units (consistent with MultiViewer's decimetres) | Used for the track map and for aligning with corner positions |
| Corners (MultiViewer) | number, angle, x/y and `length` = distance along the lap (decimetres) | Basis for fixed, driver-independent corner windows |
| `laps` | lap and sector durations, `is_pit_out_lap`; in-laps **not** flagged | In-laps derived from the `pit` endpoint |
| `stints` | compound, tyre age at stint start | Tyre context features for the ML model |
| 2026 calendar | Bahrain (Sakhir) and Saudi Arabia rounds cancelled | Fewer events available for grouped cross-validation |
| Rate limits | not documented | Client throttles requests and caches every response to disk |

## D3 — Hybrid storage

- **Choice:** PostgreSQL for metadata, lap timing, features, model runs, predictions and
  opportunities. Parquet files (`data/processed/`) for high-frequency telemetry samples,
  referenced by `lap.telemetry_path`.
- **Why:** about 700k telemetry rows per race load far faster from columnar files straight
  into pandas, while relational data benefits from constraints and queries.
- **Alternatives:** everything in PostgreSQL (simpler, but a large, slow sample table);
  everything in files (no integrity constraints and harder querying).
- **Schema management:** Alembic migrations. A test verifies that the ORM models and the
  migrations never drift apart.

## D4 — ML framing: expected section time from context features

- **Choice:** predict corner/section time from **context features only**: geometry, state at
  section entry (entry speed, gear), tyre compound and age, lap number (as a fuel proxy), track
  temperature and session type. The residual (actual − predicted) is the *potential performance
  opportunity*. Driver-controlled in-corner variables (brake point, apex/exit speed, throttle
  pickup) are used to *explain* residuals, not to predict them.
- **Why:** predicting section time from in-corner speeds mostly reproduces
  `time ≈ distance / speed`. That gives a near-perfect R², but the residuals carry no meaning.
- **Ablation:** models trained with and without in-corner features, to demonstrate this
  empirically.
- **Validation:** grouped cross-validation by event (leave-one-event-out), plus a split by
  driver. Opportunities are computed only from out-of-fold predictions. Synthetic injection of
  known time losses provides ground truth for detector precision/recall.

## D5 — Scope: 2026 season

- **Choice:** all completed 2026 sessions (qualifying, race, sprint; practice where useful).
- **Limitation:** the season is still in progress, so the dataset grows over time. Each
  experiment records the exact set of sessions it used (a dataset hash in `model_run`) to stay
  reproducible.

## D6 — Environment

- Python ≥ 3.12 (developed on 3.14), dependencies locked with `uv` (`uv.lock`).
- PostgreSQL 16 via Docker Compose.
- `pytest` for tests, `ruff` for linting and formatting.
- The PostgreSQL connection has a 3 s connect timeout, so `/health` reports `degraded` quickly
  instead of hanging when the database is down.
