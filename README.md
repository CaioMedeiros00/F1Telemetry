# F1 Telemetry Performance Analysis & Machine Learning Platform

Final-year project. A Python platform that processes Formula 1 telemetry (2026 season, from
[OpenF1](https://openf1.org)) to find where, and by how much, one driver or lap differs from
another. It uses lap, sector and corner analysis, a theoretical best lap, and machine-learning
models of expected corner performance to flag *potential performance opportunities*.

Design decisions and their justification: [docs/00-decisions.md](docs/00-decisions.md).
Telemetry pipeline and its validation: [docs/01-telemetry-pipeline.md](docs/01-telemetry-pipeline.md).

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
uv run uvicorn app.main:app --app-dir backend --reload
# http://127.0.0.1:8000/docs   — GET /health, GET /sessions, GET /sessions/{key}/laps,
#                                POST /telemetry/validate (CSV/Parquet upload)
```

## Test and lint

```bash
uv run pytest                    # PostgreSQL tests are skipped automatically if the DB is down
uv run ruff check . && uv run ruff format --check .
```

## Layout

```
backend/app/        api/ database/ ingestion/ telemetry/ storage/ services/ (later analysis/, ml/)
backend/alembic/    database migrations
backend/tests/      pytest suite
dashboard/          Plotly Dash app (Phase 4)
scripts/            CLI entry points: ingestion, feature building, training
data/               raw/cached API data and processed Parquet (not versioned)
models/             trained model artefacts (not versioned)
docs/               design decisions, data dictionary, experiment logs
```

## Status

- [x] Phase 1: Foundation (FastAPI, configuration, PostgreSQL schema and migrations, tests)
- [x] Phase 2: Telemetry ingestion, validation, cleaning, synchronisation, lap and section segmentation
- [ ] Phase 3: Lap, sector and corner analysis; deltas; theoretical best lap
- [ ] Phase 4: Visualisation (Dash)
- [ ] Phase 5: Machine learning models and evaluation
- [ ] Phase 6: ML insights and opportunity detection
- [ ] Phase 7: Integrated dashboard
- [ ] Phase 8: Evaluation

## Data and limitations

OpenF1 data is unofficial and public. It is not equivalent to team telemetry: sampling is
~3.7 Hz, brake is on/off only, and there's no setup, fuel or tyre-temperature data. All outputs
are data-driven indicators, not causal claims.
