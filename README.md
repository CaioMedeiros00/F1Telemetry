# F1 Telemetry Performance Analysis & Machine Learning Platform

Final-year project. A Python platform that processes Formula 1 telemetry (2026 season, from
[OpenF1](https://openf1.org)) to find where, and by how much, one driver or lap differs from
another. It uses lap, sector and corner analysis, a theoretical best lap, and machine-learning
models of expected corner performance to flag *potential performance opportunities*.

![Section comparison and track map](docs/img/dashboard-comparison.png)

Design decisions and their justification: [docs/00-decisions.md](docs/00-decisions.md).
Telemetry pipeline and its validation: [docs/01-telemetry-pipeline.md](docs/01-telemetry-pipeline.md).
Performance analysis methods and findings: [docs/02-analysis.md](docs/02-analysis.md).

## Requirements

- Python ≥ 3.12 and [uv](https://docs.astral.sh/uv/) (`pip install uv`)
- Docker Desktop, for PostgreSQL

## Setup

```bash
uv sync                          # create .venv and install the locked dependencies
cp .env.example .env             # adjust if needed
docker compose up -d db          # start PostgreSQL 16
uv run alembic upgrade head      # create the schema
```

## Ingest data

```bash
uv run python scripts/ingest_session.py --list 2026                  # available sessions
uv run python scripts/ingest_session.py --session-key 11322          # one session
uv run python scripts/ingest_session.py --season 2026 --meeting British --session Race
uv run python scripts/ingest_session.py --season 2026 --session Qualifying --all-meetings
```

Raw API responses are cached in `data/cache/openf1`, so re-running works offline and always uses
the same raw data. Processed telemetry is written to `data/processed/<season>/<session>/` and
lap metadata to PostgreSQL.

## Run

```bash
uv run python scripts/run_dashboard.py     # API + dashboard together
# Dashboard: http://127.0.0.1:8050    API docs: http://127.0.0.1:8000/docs
```

Or run them separately: `uv run uvicorn app.main:app --app-dir backend --reload` and
`uv run python dashboard/app.py`.

The dashboard (Plotly Dash) has three views:

* **Overview**: summary tiles, gap to the fastest lap, the classification, and each driver's
  theoretical best lap (best official sectors combined) with where the potential comes from.
* **Telemetry comparison**: two laps aligned on the track, with the time gap building up along
  the lap plus speed, throttle, brake, gear and RPM; official sector deltas; a track map coloured
  by speed or by which lap was faster in each section; and the section-by-section time
  difference. Differences below the measured ±0.05 s timing uncertainty are shown in grey.
  Clicking a section zooms the telemetry and opens its **corner detail**: entry, apex and exit
  speed, braking point, throttle pickup and more, for both laps.
* **Data quality**: why laps were excluded, the track status of valid laps (Safety Car, VSC,
  yellow flags), and a searchable table of every lap.

All calculations happen in the API; the dashboard only renders what it receives.

| Overview | Telemetry |
|---|---|
| ![Overview](docs/img/dashboard-overview.png) | ![Telemetry](docs/img/dashboard-telemetry.png) |

API endpoints: `GET /health`, `GET /sessions`, `GET /sessions/{key}/laps`,
`GET /sessions/{key}/drivers`, `GET /sessions/{key}/track`,
`GET /sessions/{key}/laps/{driver}/{lap}/telemetry`, `GET /sessions/{key}/laps/{driver}/{lap}/analysis`,
`GET /sessions/{key}/compare`, `GET /sessions/{key}/theoretical-best`, `POST /telemetry/validate`.

## Test and lint

```bash
uv run pytest                    # PostgreSQL tests are skipped automatically if the DB is down
uv run ruff check . && uv run ruff format --check .
```

## Layout

```
backend/app/        api/ database/ ingestion/ telemetry/ analysis/ storage/ services/ (later ml/)
backend/alembic/    database migrations
backend/tests/      pytest suite
dashboard/          Plotly Dash app (charts.py figure builders, api_client.py)
scripts/            CLI entry points: ingestion, feature building, training
data/               raw/cached API data and processed Parquet (not versioned)
models/             trained model artefacts (not versioned)
docs/               design decisions, data dictionary, experiment logs
```

## Status

- [x] Phase 1: Foundation (FastAPI, configuration, PostgreSQL schema and migrations, tests)
- [x] Phase 2: Telemetry ingestion, validation, cleaning, synchronisation, lap and section segmentation
- [x] Dashboard preview: overview, telemetry comparison, track map, section deltas, data quality
- [x] Phase 3: Track status and representative laps, corner metrics, time-gap trace, theoretical best lap
- [ ] Phase 4: Visualisation (Dash)
- [ ] Phase 5: Machine learning models and evaluation
- [ ] Phase 6: ML insights and opportunity detection
- [ ] Phase 7: Integrated dashboard
- [ ] Phase 8: Evaluation

## Data and limitations

OpenF1 data is unofficial and public. It is not equivalent to team telemetry: sampling is
~3.7 Hz, brake is on/off only, and there's no setup, fuel or tyre-temperature data. All outputs
are data-driven indicators, not causal claims.
