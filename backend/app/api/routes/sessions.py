from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import models
from app.database import repositories as repo
from app.database.connection import get_db
from app.schemas.analysis import (
    DriverSummary,
    LapAnalysis,
    LapComparison,
    LapTelemetry,
    SessionTheoretical,
    TrackLayout,
)
from app.schemas.sessions import LapOut, SessionOut
from app.services import session_service as service
from app.storage.telemetry_store import TelemetryStore

router = APIRouter(prefix="/sessions", tags=["sessions"])

Db = Annotated[Session, Depends(get_db)]


@router.get("", response_model=list[SessionOut])
def list_sessions(db: Db) -> list[SessionOut]:
    return [SessionOut(**row) for row in repo.list_sessions(db)]


@router.get("/{session_key}/laps", response_model=list[LapOut])
def list_laps(session_key: int, db: Db) -> list[LapOut]:
    session = repo.get_session(db, session_key)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session {session_key} not found")
    return [
        LapOut(
            driver_number=participation.driver_number,
            driver=driver.acronym,
            team_name=participation.team_name,
            team_colour=participation.team_colour,
            lap_number=lap.lap_number,
            lap_time_s=lap.lap_time_s,
            sector1_s=lap.sector1_s,
            sector2_s=lap.sector2_s,
            sector3_s=lap.sector3_s,
            compound=lap.compound,
            tyre_age_laps=lap.tyre_age_laps,
            is_pit_out_lap=lap.is_pit_out_lap,
            is_pit_in_lap=lap.is_pit_in_lap,
            is_valid=lap.is_valid,
            invalid_reason=lap.invalid_reason,
            track_status=lap.track_status,
            is_representative=lap.is_representative,
            start_source=lap.start_source,
            distance_m=lap.distance_m,
            max_gap_s=lap.max_gap_s,
        )
        for lap, participation, driver in repo.list_laps(db, session.id)
    ]


def _session_or_404(db: Session, session_key: int) -> models.F1Session:
    session = repo.get_session(db, session_key)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session {session_key} not found")
    if session.telemetry_dir is None:
        raise HTTPException(status_code=409, detail=f"Session {session_key} is not processed")
    return session


def _store(request: Request) -> TelemetryStore:
    return request.app.state.store


@router.get("/{session_key}/drivers", response_model=list[DriverSummary])
def drivers(session_key: int, db: Db) -> list[DriverSummary]:
    """Drivers ranked by best valid lap, with gap to the fastest."""
    return service.driver_summary(db, _session_or_404(db, session_key))


@router.get("/{session_key}/track", response_model=TrackLayout)
def track(session_key: int, db: Db) -> TrackLayout:
    """Circuit outline, corners and track-section boundaries."""
    return service.track_layout(db, _session_or_404(db, session_key))


@router.get(
    "/{session_key}/laps/{driver_number}/{lap_number}/telemetry", response_model=LapTelemetry
)
def lap_telemetry(
    session_key: int, driver_number: int, lap_number: int, db: Db, request: Request
) -> LapTelemetry:
    session = _session_or_404(db, session_key)
    try:
        return service.lap_telemetry(db, _store(request), session, driver_number, lap_number)
    except service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{session_key}/compare", response_model=LapComparison)
def compare(
    session_key: int,
    driver_a: int,
    lap_a: int,
    driver_b: int,
    lap_b: int,
    db: Db,
    request: Request,
) -> LapComparison:
    """Section-by-section time difference between two laps (A minus B)."""
    session = _session_or_404(db, session_key)
    try:
        return service.compare_laps(
            db, _store(request), session, (driver_a, lap_a), (driver_b, lap_b)
        )
    except service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{session_key}/laps/{driver_number}/{lap_number}/analysis", response_model=LapAnalysis)
def lap_analysis(
    session_key: int, driver_number: int, lap_number: int, db: Db, request: Request
) -> LapAnalysis:
    """Lap metrics and corner metrics for every section of one lap."""
    session = _session_or_404(db, session_key)
    try:
        return service.lap_analysis(db, _store(request), session, driver_number, lap_number)
    except service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{session_key}/theoretical-best", response_model=SessionTheoretical)
def theoretical_best(session_key: int, db: Db, request: Request) -> SessionTheoretical:
    """Each driver's theoretical best lap (best sectors / sections) and the session ideal lap."""
    return service.theoretical_best(db, _store(request), _session_or_404(db, session_key))
