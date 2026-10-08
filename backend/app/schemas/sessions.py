from datetime import datetime

from pydantic import BaseModel


class SessionOut(BaseModel):
    session_key: int
    session_name: str
    session_type: str
    meeting_key: int
    meeting_name: str
    season: int
    date_start: datetime | None
    processed: bool
    n_laps: int
    n_valid_laps: int


class LapOut(BaseModel):
    driver_number: int
    driver: str
    team_name: str | None
    team_colour: str | None
    lap_number: int
    lap_time_s: float | None
    sector1_s: float | None
    sector2_s: float | None
    sector3_s: float | None
    compound: str | None
    tyre_age_laps: int | None
    is_pit_out_lap: bool
    is_pit_in_lap: bool
    is_valid: bool
    invalid_reason: str | None
    track_status: str | None
    is_representative: bool
    start_source: str | None
    distance_m: float | None
    max_gap_s: float | None
