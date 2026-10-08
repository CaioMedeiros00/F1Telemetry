from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.main import create_app
from app.services.ingestion_service import ingest_session
from app.storage.telemetry_store import TelemetryStore
from tests.fake_openf1 import FakeOpenF1Client

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def sqlite_url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'test.db').as_posix()}"


@pytest.fixture
def client(sqlite_url: str) -> TestClient:
    return TestClient(create_app(Settings(database_url=sqlite_url)))


def alembic_config(database_url: str) -> Config:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture
def migrated_sqlite_url(sqlite_url: str) -> str:
    command.upgrade(alembic_config(sqlite_url), "head")
    return sqlite_url


@pytest.fixture
def ingested(migrated_sqlite_url, tmp_path):
    """The real-data fixture ingested into a fresh database and telemetry store."""
    store = TelemetryStore(tmp_path / "data")
    engine = create_engine(migrated_sqlite_url)
    with Session(engine) as db:
        summary = ingest_session(FakeOpenF1Client.SESSION_KEY, FakeOpenF1Client(), db, store)
    yield summary, engine, store, migrated_sqlite_url
    engine.dispose()


@pytest.fixture
def api(ingested) -> TestClient:
    """API client backed by the ingested fixture."""
    *_, url = ingested
    store_dir = ingested[2].data_dir
    return TestClient(create_app(Settings(database_url=url, data_dir=store_dir)))
