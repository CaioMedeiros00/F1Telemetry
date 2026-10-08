"""Database access functions. All writes are idempotent upserts keyed on OpenF1 identifiers,
so re-ingesting a session updates rows instead of duplicating them."""

from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import case, delete, func, insert, select
from sqlalchemy.orm import Session

from app.database import models
from app.telemetry import track


def _upsert[ModelT: models.Base](
    db: Session, model: type[ModelT], keys: dict[str, Any], values: dict[str, Any]
) -> ModelT:
    row = db.scalars(select(model).filter_by(**keys)).one_or_none()
    if row is None:
        row = model(**keys, **values)
        db.add(row)
    else:
        for name, value in values.items():
            setattr(row, name, value)
    db.flush()
    return row


def _clean(value: Any) -> Any:
    """Convert pandas/numpy scalars (incl. NaN/NaT) into plain Python values for SQL."""
    if value is None or (isinstance(value, float) and np.isnan(value)) or value is pd.NaT:
        return None
    if isinstance(value, pd.Timestamp):
        # Python datetimes (and PostgreSQL) have microsecond resolution.
        return value.round("us").to_pydatetime()
    if isinstance(value, np.generic):
        value = value.item()
        return None if isinstance(value, float) and np.isnan(value) else value
    return value


def upsert_circuit(db: Session, circuit: track.Circuit) -> models.Circuit:
    row = _upsert(
        db,
        models.Circuit,
        {"circuit_key": circuit.circuit_key},
        {
            "short_name": circuit.short_name,
            "rotation_deg": circuit.rotation_deg,
            "outline": {"x": circuit.outline_x.tolist(), "y": circuit.outline_y.tolist()},
        },
    )
    db.execute(
        delete(models.Corner).where(
            models.Corner.circuit_id == row.id, models.Corner.season == circuit.season
        )
    )
    db.add_all(
        models.Corner(
            circuit_id=row.id,
            season=circuit.season,
            number=c.number,
            letter=c.letter,
            distance_m=c.distance_m if c.distance_m is not None else float("nan"),
            angle_deg=c.angle_deg,
            x=c.x,
            y=c.y,
        )
        for c in circuit.corners
    )
    db.flush()
    return row


def upsert_meeting(db: Session, meeting: dict[str, Any], circuit_id: int) -> models.Meeting:
    return _upsert(
        db,
        models.Meeting,
        {"meeting_key": meeting["meeting_key"]},
        {
            "season": meeting["year"],
            "name": meeting["meeting_name"],
            "circuit_id": circuit_id,
            "country_name": meeting.get("country_name"),
            "date_start": _parse_dt(meeting.get("date_start")),
        },
    )


def upsert_session(db: Session, session: dict[str, Any], meeting_id: int) -> models.F1Session:
    return _upsert(
        db,
        models.F1Session,
        {"session_key": session["session_key"]},
        {
            "meeting_id": meeting_id,
            "name": session["session_name"],
            "session_type": session["session_type"],
            "date_start": _parse_dt(session.get("date_start")),
            "date_end": _parse_dt(session.get("date_end")),
        },
    )


def upsert_drivers(db: Session, session_id: int, drivers: pd.DataFrame) -> dict[int, int]:
    """Upsert drivers and their participation; returns {driver_number: driver.id}."""
    ids = {}
    for d in drivers.itertuples():
        driver = _upsert(db, models.Driver, {"acronym": d.acronym}, {"full_name": d.full_name})
        _upsert(
            db,
            models.SessionDriver,
            {"session_id": session_id, "driver_id": driver.id},
            {
                "driver_number": int(d.driver_number),
                "team_name": _clean(d.team_name),
                "team_colour": _clean(d.team_colour),
            },
        )
        ids[int(d.driver_number)] = driver.id
    return ids


LAP_FIELDS = (
    "date_start",
    "sector1_s",
    "sector2_s",
    "sector3_s",
    "i1_speed_kmh",
    "i2_speed_kmh",
    "speed_trap_kmh",
    "is_pit_out_lap",
    "is_pit_in_lap",
    "stint",
    "compound",
    "tyre_age_laps",
    "is_valid",
    "invalid_reason",
    "start_time",
    "start_source",
    "distance_m",
    "n_samples",
    "max_gap_s",
    "track_status",
    "is_representative",
)


def upsert_laps(
    db: Session,
    session_id: int,
    laps: pd.DataFrame,
    driver_ids: dict[int, int],
    telemetry_path: str | None,
) -> int:
    count = 0
    for lap in laps.to_dict("records"):
        driver_id = driver_ids.get(int(lap["driver_number"]))
        if driver_id is None:
            continue
        values = {name: _clean(lap.get(name)) for name in LAP_FIELDS}
        values["lap_time_s"] = _clean(lap.get("lap_duration_s"))
        values["is_pit_out_lap"] = bool(values["is_pit_out_lap"])
        values["is_pit_in_lap"] = bool(values["is_pit_in_lap"])
        values["is_valid"] = bool(values["is_valid"])
        values["is_representative"] = bool(values["is_representative"])
        for name in ("stint", "tyre_age_laps", "n_samples"):
            if values[name] is not None:
                values[name] = int(values[name])
        values["telemetry_path"] = telemetry_path
        _upsert(
            db,
            models.Lap,
            {
                "session_id": session_id,
                "driver_id": driver_id,
                "lap_number": int(lap["lap_number"]),
            },
            values,
        )
        count += 1
    return count


FEATURE_FIELDS = (
    "track_status",
    "section_time_s",
    "corner_type",
    "has_speed_minimum",
    "approach_speed_kmh",
    "entry_speed_kmh",
    "apex_speed_kmh",
    "apex_offset_m",
    "exit_speed_kmh",
    "end_speed_kmh",
    "brake_used",
    "brake_to_apex_m",
    "braking_time_s",
    "max_decel_ms2",
    "throttle_pickup_m",
    "full_throttle_m",
    "exit_accel_ms2",
    "mean_throttle_pct",
    "min_gear",
    "n_samples",
    "max_gap_s",
)


def replace_section_features(
    db: Session, session_id: int, circuit_id: int, season: int, features: pd.DataFrame
) -> int:
    """Replace all corner features of a session (they are fully recomputed on ingestion)."""
    lap_ids = {
        (participation.driver_number, lap.lap_number): lap.id
        for lap, participation, _ in list_laps(db, session_id)
    }
    section_ids = {
        s.section_index: s.id
        for s in db.scalars(
            select(models.TrackSection).filter_by(circuit_id=circuit_id, season=season)
        )
    }
    db.execute(
        delete(models.SectionFeature).where(
            models.SectionFeature.lap_id.in_(
                select(models.Lap.id).where(models.Lap.session_id == session_id)
            )
        )
    )
    rows = []
    for f in features.to_dict("records"):
        lap_id = lap_ids.get((int(f["driver_number"]), int(f["lap_number"])))
        section_id = section_ids.get(int(f["section_index"]))
        if lap_id is None or section_id is None or _clean(f.get("section_time_s")) is None:
            continue
        values = {name: _clean(f.get(name)) for name in FEATURE_FIELDS}
        for name in ("min_gear", "n_samples"):
            if values[name] is not None:
                values[name] = int(values[name])
        for name in ("brake_used", "has_speed_minimum"):
            if values[name] is not None:
                values[name] = bool(values[name])
        rows.append({"lap_id": lap_id, "section_id": section_id, **values})
    if rows:
        db.execute(insert(models.SectionFeature), rows)
    db.flush()
    return len(rows)


def mark_session_processed(
    db: Session, session: models.F1Session, reference_distance_m: float, telemetry_dir: str
) -> None:
    session.processed_at = datetime.now(UTC)
    session.reference_distance_m = _clean(reference_distance_m)
    session.telemetry_dir = telemetry_dir
    db.flush()


def load_sections(db: Session, circuit_id: int, season: int) -> list[track.TrackSection]:
    rows = db.scalars(
        select(models.TrackSection)
        .filter_by(circuit_id=circuit_id, season=season)
        .order_by(models.TrackSection.section_index)
    ).all()
    return [
        track.TrackSection(
            index=r.section_index,
            name=r.name,
            corner_numbers=tuple(int(n) for n in r.corner_numbers.split(",") if n),
            start_gate=track.Gate(r.gate_x, r.gate_y, r.gate_dx, r.gate_dy),
            start_ref_m=r.start_ref_m,
        )
        for r in rows
    ]


def save_sections(
    db: Session,
    circuit_id: int,
    season: int,
    sections: list[track.TrackSection],
    reference_session_key: int,
) -> None:
    db.execute(
        delete(models.TrackSection).where(
            models.TrackSection.circuit_id == circuit_id, models.TrackSection.season == season
        )
    )
    db.add_all(
        models.TrackSection(
            circuit_id=circuit_id,
            season=season,
            section_index=s.index,
            name=s.name,
            corner_numbers=",".join(str(n) for n in s.corner_numbers),
            start_ref_m=s.start_ref_m,
            gate_x=s.start_gate.x,
            gate_y=s.start_gate.y,
            gate_dx=s.start_gate.dx,
            gate_dy=s.start_gate.dy,
            reference_session_key=reference_session_key,
        )
        for s in sections
    )
    db.flush()


def list_sessions(db: Session) -> list[dict[str, Any]]:
    lap_counts = (
        select(
            models.Lap.session_id,
            func.count().label("n_laps"),
            func.sum(case((models.Lap.is_valid, 1), else_=0)).label("n_valid_laps"),
        )
        .group_by(models.Lap.session_id)
        .subquery()
    )
    stmt = (
        select(models.F1Session, models.Meeting, lap_counts.c.n_laps, lap_counts.c.n_valid_laps)
        .join(models.Meeting, models.F1Session.meeting_id == models.Meeting.id)
        .outerjoin(lap_counts, lap_counts.c.session_id == models.F1Session.id)
        .order_by(models.F1Session.date_start)
    )
    return [
        {
            "session_key": s.session_key,
            "session_name": s.name,
            "session_type": s.session_type,
            "meeting_key": m.meeting_key,
            "meeting_name": m.name,
            "season": m.season,
            "date_start": s.date_start,
            "processed": s.processed_at is not None,
            "n_laps": n_laps or 0,
            "n_valid_laps": int(n_valid or 0),
        }
        for s, m, n_laps, n_valid in db.execute(stmt).all()
    ]


def get_session(db: Session, session_key: int) -> models.F1Session | None:
    return db.scalars(select(models.F1Session).filter_by(session_key=session_key)).one_or_none()


def list_laps(
    db: Session, session_id: int
) -> list[tuple[models.Lap, models.SessionDriver, models.Driver]]:
    stmt = (
        select(models.Lap, models.SessionDriver, models.Driver)
        .join(models.Driver, models.Lap.driver_id == models.Driver.id)
        .join(
            models.SessionDriver,
            (models.SessionDriver.driver_id == models.Lap.driver_id)
            & (models.SessionDriver.session_id == models.Lap.session_id),
        )
        .where(models.Lap.session_id == session_id)
        .order_by(models.SessionDriver.driver_number, models.Lap.lap_number)
    )
    return [tuple(row) for row in db.execute(stmt).all()]


def get_lap(
    db: Session, session_id: int, driver_number: int, lap_number: int
) -> tuple[models.Lap, models.SessionDriver, models.Driver] | None:
    stmt = (
        select(models.Lap, models.SessionDriver, models.Driver)
        .join(models.Driver, models.Lap.driver_id == models.Driver.id)
        .join(
            models.SessionDriver,
            (models.SessionDriver.driver_id == models.Lap.driver_id)
            & (models.SessionDriver.session_id == models.Lap.session_id),
        )
        .where(
            models.Lap.session_id == session_id,
            models.SessionDriver.driver_number == driver_number,
            models.Lap.lap_number == lap_number,
        )
    )
    row = db.execute(stmt).one_or_none()
    return tuple(row) if row is not None else None


def _parse_dt(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    return pd.Timestamp(value).to_pydatetime()
