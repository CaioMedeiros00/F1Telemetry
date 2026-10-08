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
    distance_ref_m: list[float | None] = Field(
        default=[], description="Position mapped onto the session reference lap (aligned)"
    )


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
    sectors: list["SectorDelta"] = []
    trace: "DeltaTrace | None" = None
    corners_a: list["CornerMetricsOut"] = []
    corners_b: list["CornerMetricsOut"] = []


class CornerMetricsOut(BaseModel):
    """Corner metrics of one section of one lap; definitions in analysis/corner_analysis.py."""

    section_index: int
    section_name: str
    track_status: str | None
    section_time_s: float | None
    corner_type: str | None = Field(description="braking, lift or flat")
    has_speed_minimum: bool | None
    approach_speed_kmh: float | None
    entry_speed_kmh: float | None
    apex_speed_kmh: float | None
    apex_offset_m: float | None
    exit_speed_kmh: float | None
    end_speed_kmh: float | None
    brake_used: bool | None
    brake_to_apex_m: float | None
    braking_time_s: float | None
    max_decel_ms2: float | None
    throttle_pickup_m: float | None
    full_throttle_m: float | None
    exit_accel_ms2: float | None
    mean_throttle_pct: float | None
    min_gear: float | None


class LapMetricsOut(BaseModel):
    lap_time_s: float
    distance_m: float
    avg_speed_kmh: float
    max_speed_kmh: float
    min_speed_kmh: float
    full_throttle_pct: float
    braking_pct: float
    braking_zones: int
    gear_changes: int
    max_decel_ms2: float
    max_accel_ms2: float


class LapAnalysis(BaseModel):
    driver_number: int
    driver: str
    lap_number: int
    track_status: str | None
    is_representative: bool
    metrics: LapMetricsOut
    corners: list[CornerMetricsOut]


class SectorDelta(BaseModel):
    name: str
    time_a_s: float | None
    time_b_s: float | None
    delta_s: float | None


class DeltaTrace(BaseModel):
    """Time gap A − B along the reference distance (positive: A behind)."""

    distance_ref_m: list[float]
    delta_s: list[float]
    speed_a_kmh: list[float]
    speed_b_kmh: list[float]


class TheoreticalItem(BaseModel):
    name: str
    best_s: float
    best_lap_number: int
    on_best_lap_s: float | None
    gain_s: float | None


class TheoreticalBest(BaseModel):
    driver_number: int
    driver: str
    best_lap_s: float
    best_lap_number: int
    theoretical_sectors_s: float | None
    theoretical_sections_s: float | None
    potential_sectors_s: float | None
    potential_sections_s: float | None
    sectors: list[TheoreticalItem]
    sections: list[TheoreticalItem]


class IdealItem(BaseModel):
    name: str
    best_s: float
    driver_number: int
    driver: str
    lap_number: int


class SessionTheoretical(BaseModel):
    fastest_lap_s: float | None
    ideal_sectors_s: float | None = Field(
        description="Best official sector times by any driver, summed (primary estimate)"
    )
    ideal_sections_s: float | None = Field(
        description="Best section times by any driver, summed (noise-biased indicator)"
    )
    ideal_sectors: list[IdealItem]
    ideal_sections: list[IdealItem]
    drivers: list[TheoreticalBest]


LapComparison.model_rebuild()
