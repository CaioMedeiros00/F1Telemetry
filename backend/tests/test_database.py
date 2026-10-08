import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.connection import build_engine, is_database_reachable
from app.database.models import Base, Circuit, Driver, F1Session, Lap, Meeting
from tests.conftest import alembic_config

EXPECTED_TABLES = {
    "circuit",
    "corner",
    "meeting",
    "session",
    "driver",
    "session_driver",
    "lap",
    "track_section",
}


def test_migrations_create_core_tables(migrated_sqlite_url: str) -> None:
    tables = set(inspect(create_engine(migrated_sqlite_url)).get_table_names())

    assert tables >= EXPECTED_TABLES


def test_migrations_match_orm_models(migrated_sqlite_url: str) -> None:
    """Guards against the ORM and the migration history drifting apart."""
    with create_engine(migrated_sqlite_url).connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)

    assert diff == []


def test_migrations_downgrade_to_empty(migrated_sqlite_url: str) -> None:
    command.downgrade(alembic_config(migrated_sqlite_url), "base")

    tables = set(inspect(create_engine(migrated_sqlite_url)).get_table_names())
    assert tables.isdisjoint(EXPECTED_TABLES)


def _seed_session(db: Session) -> tuple[F1Session, Driver]:
    circuit = Circuit(circuit_key=2, short_name="Silverstone")
    db.add(circuit)
    db.flush()
    meeting = Meeting(
        meeting_key=1289, season=2026, name="British Grand Prix", circuit_id=circuit.id
    )
    db.add(meeting)
    db.flush()
    session = F1Session(
        session_key=11322, meeting_id=meeting.id, name="Qualifying", session_type="Qualifying"
    )
    driver = Driver(acronym="VER", full_name="Max VERSTAPPEN")
    db.add_all([session, driver])
    db.flush()
    return session, driver


def test_lap_number_is_unique_per_driver_and_session(migrated_sqlite_url: str) -> None:
    with Session(create_engine(migrated_sqlite_url)) as db:
        session, driver = _seed_session(db)
        db.add(Lap(session_id=session.id, driver_id=driver.id, lap_number=2, lap_time_s=90.186))
        db.flush()

        db.add(Lap(session_id=session.id, driver_id=driver.id, lap_number=2, lap_time_s=91.0))
        with pytest.raises(IntegrityError):
            db.flush()


@pytest.mark.postgres
def test_postgres_migrations_apply() -> None:
    url = Settings().database_url  # from F1PERF_DATABASE_URL or .env
    if not url or not url.startswith("postgresql") or not is_database_reachable(build_engine(url)):
        pytest.skip("PostgreSQL not reachable (start it with `docker compose up -d db`)")

    command.upgrade(alembic_config(url), "head")

    assert set(inspect(build_engine(url)).get_table_names()) >= EXPECTED_TABLES
