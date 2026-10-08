from typing import Literal

from pydantic import BaseModel, Field


class DriverSummary(BaseModel):
    position: int | None = Field(description="Rank by best valid lap (None: no valid lap)")
    driver_number: int
    driver: str
    full_name: str
    team_name: str | None
    team_colour: str | None
    n_laps: int
    n_valid_laps: int
    best_lap_s: float | None
    best_lap_number: int | None
    gap_to_fastest_s: float | None


class LapTelemetry(BaseModel):
    """Columnar samples of one lap (lists are aligned; missing values are null)."""

    driver_number: int
    driver: str
    lap_number: int
    lap_time_s: float | None
    is_valid: bool
    distance_m: list[float | None]
    time_s: list[float | None]
    speed_kmh: list[float | None]
    throttle_pct: list[float | None]
    brake: list[float | None]
    gear: list[float | None]
    rpm: list[float | None]
    x: list[float | None]
    y: list[float | None]
    section_index: list[float | None]


class CornerOut(BaseModel):
    number: int
    letter: str
    x: float | None
    y: float | None
    angle_deg: float | None


class SectionOut(BaseModel):
    index: int
    name: str
    corner_numbers: list[int]
    start_ref_m: float
    gate_x: float
    gate_y: float


class TrackLayout(BaseModel):
    circuit: str
    rotation_deg: float
    outline_x: list[float]
    outline_y: list[float]
    corners: list[CornerOut]
    sections: list[SectionOut]


class LapRefOut(BaseModel):
    driver_number: int
    driver: str
    team_colour: str | None
    lap_number: int
    lap_time_s: float | None


class SectionDelta(BaseModel):
    index: int
    name: str
    time_a_s: float | None
    time_b_s: float | None
    delta_s: float | None = Field(description="A minus B: negative means A was faster")
    faster: Literal["a", "b"] | None
    within_uncertainty: bool = Field(
        description="True when |delta| is below the measured section-timing uncertainty"
    )


class LapComparison(BaseModel):
    lap_a: LapRefOut
    lap_b: LapRefOut
    lap_time_delta_s: float | None = Field(description="A minus B")
    timing_uncertainty_s: float
    sections: list[SectionDelta]
