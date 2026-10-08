"""Ingestion service and API endpoints, end to end on the real-data fixture (no network)."""

import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import models
from app.main import create_app
from app.services.ingestion_service import ingest_session
from app.storage.telemetry_store import TelemetryStore
from tests.fake_openf1 import FakeOpenF1Client


@pytest.fixture
def ingested(migrated_sqlite_url, tmp_path):
    store = TelemetryStore(tmp_path / "data")
    engine = create_engine(migrated_sqlite_url)
    with Session(engine) as db:
        summary = ingest_session(FakeOpenF1Client.SESSION_KEY, FakeOpenF1Client(), db, store)
    yield summary, engine, store, migrated_sqlite_url
    engine.dispose()


def test_ingestion_persists_session_laps_and_sections(ingested) -> None:
    summary, engine, store, _ = ingested

    assert summary.n_laps == 3 and summary.n_valid_laps == 1
    assert not summary.sections_reused
    with Session(engine) as db:
        session = db.scalars(select(models.F1Session)).one()
        assert session.processed_at is not None
        assert db.scalar(select(func.count()).select_from(models.Lap)) == 3
        assert db.scalar(select(func.count()).select_from(models.TrackSection)) == len(
            summary.sections
        )
        lap2 = db.scalars(select(models.Lap).filter_by(lap_number=2)).one()
        assert lap2.is_valid and lap2.start_source == "line_crossing"
        assert lap2.compound == "SOFT" and lap2.tyre_age_laps == 3

    samples = store.read(summary.telemetry_dir, "samples", lap_number=2)
    assert len(samples) > 300 and (samples["lap_number"] == 2).all()


def test_reingestion_is_idempotent_and_reuses_sections(ingested) -> None:
    _, engine, store, _ = ingested

    with Session(engine) as db:
        again = ingest_session(FakeOpenF1Client.SESSION_KEY, FakeOpenF1Client(), db, store)
        assert again.sections_reused
        assert db.scalar(select(func.count()).select_from(models.Lap)) == 3
        assert db.scalar(select(func.count()).select_from(models.F1Session)) == 1


def test_sessions_and_laps_endpoints(ingested) -> None:
    *_, url = ingested
    client = TestClient(create_app(Settings(database_url=url)))

    sessions = client.get("/sessions").json()
    laps = client.get(f"/sessions/{FakeOpenF1Client.SESSION_KEY}/laps").json()

    assert sessions[0]["session_key"] == FakeOpenF1Client.SESSION_KEY
    assert sessions[0]["n_laps"] == 3 and sessions[0]["n_valid_laps"] == 1
    assert [lap["lap_number"] for lap in laps] == [2, 3, 4]
    assert laps[0]["driver"] == "AAA" and laps[0]["lap_time_s"] == pytest.approx(90.186)
    assert laps[1]["invalid_reason"] == "pit_in_lap"


def test_unknown_session_is_404(migrated_sqlite_url) -> None:
    client = TestClient(create_app(Settings(database_url=migrated_sqlite_url)))

    assert client.get("/sessions/999/laps").status_code == 404


def test_validate_endpoint_reports_problems(client: TestClient) -> None:
    csv = (
        "date,driver_number,speed_kmh,throttle_pct,brake,gear,rpm\n"
        "2026-07-04T15:00:00Z,1,300,100,0,8,11000\n"
        "2026-07-04T15:00:00Z,1,999,100,0,8,11000\n"
    )
    response = client.post(
        "/telemetry/validate", files={"file": ("lap.csv", io.BytesIO(csv.encode()), "text/csv")}
    )

    checks = {issue["check"] for issue in response.json()["issues"]}
    assert response.status_code == 200
    assert checks == {"out_of_range", "duplicate_timestamp"}


def test_validate_endpoint_rejects_unknown_formats(client: TestClient) -> None:
    response = client.post(
        "/telemetry/validate", files={"file": ("lap.xlsx", io.BytesIO(b"data"), "x")}
    )

    assert response.status_code == 422
