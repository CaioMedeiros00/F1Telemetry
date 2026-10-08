from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import repositories as repo
from app.database.connection import get_db
from app.schemas.sessions import LapOut, SessionOut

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
            start_source=lap.start_source,
            distance_m=lap.distance_m,
            max_gap_s=lap.max_gap_s,
        )
        for lap, participation, driver in repo.list_laps(db, session.id)
    ]
