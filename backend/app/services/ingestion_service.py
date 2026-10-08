"""Session ingestion: OpenF1 → processing pipeline → Parquet + PostgreSQL."""

from dataclasses import dataclass, field

import pandas as pd
from sqlalchemy.orm import Session

from app.analysis.session_analysis import analyse_session
from app.database import repositories as repo
from app.ingestion.openf1_client import OpenF1Client
from app.ingestion.openf1_source import attach_tyres, fetch_session
from app.schemas.telemetry import ValidationIssue
from app.storage.telemetry_store import TelemetryStore
from app.telemetry.processor import process_session


@dataclass
class IngestionSummary:
    session_key: int
    meeting_name: str
    session_name: str
    n_drivers: int
    n_laps: int
    n_valid_laps: int
    n_representative_laps: int
    n_section_features: int
    track_status: dict[str, int]
    n_samples: int
    sections: list[str]
    sections_reused: bool
    reference_lap: tuple[int, int] | None
    reference_distance_m: float
    telemetry_dir: str
    cleaning_log: dict[str, int] = field(default_factory=dict)
    raw_issues: list[ValidationIssue] = field(default_factory=list)
    lap_issues: list[ValidationIssue] = field(default_factory=list)
    invalid_reasons: dict[str, int] = field(default_factory=dict)


def ingest_session(
    session_key: int,
    client: OpenF1Client,
    db: Session,
    store: TelemetryStore,
    driver_numbers: list[int] | None = None,
    redefine_sections: bool = False,
) -> IngestionSummary:
    """Download, process and persist one session. Commits on success, rolls back on error.

    Track sections already stored for the circuit and season are reused so every session is
    split identically; ``redefine_sections`` derives them again from this session instead.
    Sessions processed with the old definition should then be re-ingested.
    """
    raw = fetch_session(client, session_key, driver_numbers)
    laps = attach_tyres(raw.laps, raw.stints)
    season = int(raw.session["year"])

    try:
        circuit_row = repo.upsert_circuit(db, raw.circuit)
        existing_sections = (
            [] if redefine_sections else repo.load_sections(db, circuit_row.id, season)
        )
        processed = process_session(
            raw.car_data, raw.location, laps, raw.circuit, sections=existing_sections or None
        )
        if not existing_sections and processed.sections:
            repo.save_sections(db, circuit_row.id, season, processed.sections, session_key)

        analysis = analyse_session(
            processed,
            raw.circuit,
            raw.race_control,
            pd.Timestamp(raw.session["date_end"]) if raw.session.get("date_end") else None,
        )
        telemetry_dir = store.write(
            season,
            session_key,
            {
                "samples": processed.samples,
                "laps": analysis.laps,
                "section_times": analysis.section_times,
                "section_features": analysis.section_features,
            },
        ).as_posix()

        meeting_row = repo.upsert_meeting(db, raw.meeting, circuit_row.id)
        session_row = repo.upsert_session(db, raw.session, meeting_row.id)
        driver_ids = repo.upsert_drivers(db, session_row.id, raw.drivers)
        n_laps = repo.upsert_laps(db, session_row.id, analysis.laps, driver_ids, telemetry_dir)
        n_features = repo.replace_section_features(
            db, session_row.id, circuit_row.id, season, analysis.section_features
        )
        repo.mark_session_processed(db, session_row, processed.reference_distance_m, telemetry_dir)
        db.commit()
    except Exception:
        db.rollback()
        raise

    lap_table = analysis.laps
    return IngestionSummary(
        session_key=session_key,
        meeting_name=raw.meeting.get("meeting_name", ""),
        session_name=raw.session["session_name"],
        n_drivers=len(driver_ids),
        n_laps=n_laps,
        n_valid_laps=int(lap_table["is_valid"].sum()),
        n_representative_laps=int(lap_table["is_representative"].sum()),
        n_section_features=n_features,
        track_status=lap_table["track_status"].value_counts().to_dict(),
        n_samples=len(processed.samples),
        sections=[s.name for s in processed.sections],
        sections_reused=bool(existing_sections),
        reference_lap=processed.reference_lap,
        reference_distance_m=processed.reference_distance_m,
        telemetry_dir=telemetry_dir,
        cleaning_log={k: v for k, v in processed.cleaning_log.items() if v},
        raw_issues=processed.raw_validation.issues,
        lap_issues=processed.lap_validation.issues,
        invalid_reasons=lap_table["invalid_reason"].value_counts().to_dict(),
    )
