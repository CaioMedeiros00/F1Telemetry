"""Read-side services for sessions: driver ranking, lap telemetry, track layout, comparison.

All computation for the dashboard happens here; the dashboard only renders the results.
"""

import math

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.database import models
from app.database import repositories as repo
from app.schemas.analysis import (
    CornerOut,
    DriverSummary,
    LapComparison,
    LapRefOut,
    LapTelemetry,
    SectionDelta,
    SectionOut,
    TrackLayout,
)
from app.storage.telemetry_store import TelemetryStore
from app.telemetry.segmentation import SECTION_TIMING_UNCERTAINTY_S

TELEMETRY_COLUMNS = (
    "distance_m",
    "time_s",
    "speed_kmh",
    "throttle_pct",
    "brake",
    "gear",
    "rpm",
    "x",
    "y",
    "section_index",
)


class NotFoundError(LookupError):
    pass


def driver_summary(db: Session, session: models.F1Session) -> list[DriverSummary]:
    rows = repo.list_laps(db, session.id)
    by_driver: dict[int, dict] = {}
    for lap, participation, driver in rows:
        entry = by_driver.setdefault(
            participation.driver_number,
            {
                "participation": participation,
                "driver": driver,
                "laps": 0,
                "valid": 0,
                "best": None,
                "best_lap": None,
            },
        )
        entry["laps"] += 1
        if lap.is_valid and lap.lap_time_s is not None:
            entry["valid"] += 1
            if entry["best"] is None or lap.lap_time_s < entry["best"]:
                entry["best"], entry["best_lap"] = lap.lap_time_s, lap.lap_number

    timed = sorted(
        (e for e in by_driver.values() if e["best"] is not None), key=lambda e: e["best"]
    )
    fastest = timed[0]["best"] if timed else None
    untimed = [e for e in by_driver.values() if e["best"] is None]
    return [
        DriverSummary(
            position=i + 1 if e["best"] is not None else None,
            driver_number=e["participation"].driver_number,
            driver=e["driver"].acronym,
            full_name=e["driver"].full_name,
            team_name=e["participation"].team_name,
            team_colour=e["participation"].team_colour,
            n_laps=e["laps"],
            n_valid_laps=e["valid"],
            best_lap_s=e["best"],
            best_lap_number=e["best_lap"],
            gap_to_fastest_s=e["best"] - fastest if e["best"] is not None else None,
        )
        for i, e in enumerate(timed + untimed)
    ]


def lap_telemetry(
    db: Session,
    store: TelemetryStore,
    session: models.F1Session,
    driver_number: int,
    lap_number: int,
) -> LapTelemetry:
    lap, participation, driver = _lap(db, session, driver_number, lap_number)
    samples = store.read(session.telemetry_dir, "samples", driver_number, lap_number)
    samples = samples.sort_values("time_s")
    columns = {col: _as_list(samples[col]) if col in samples else [] for col in TELEMETRY_COLUMNS}
    return LapTelemetry(
        driver_number=participation.driver_number,
        driver=driver.acronym,
        lap_number=lap.lap_number,
        lap_time_s=lap.lap_time_s,
        is_valid=lap.is_valid,
        **columns,
    )


def track_layout(db: Session, session: models.F1Session) -> TrackLayout:
    meeting = session.meeting
    circuit = db.get(models.Circuit, meeting.circuit_id)
    corners = sorted(
        (c for c in circuit.corners if c.season == meeting.season), key=lambda c: c.number
    )
    sections = repo.load_sections(db, circuit.id, meeting.season)
    outline = circuit.outline or {"x": [], "y": []}
    return TrackLayout(
        circuit=circuit.short_name,
        rotation_deg=circuit.rotation_deg or 0.0,
        outline_x=outline["x"],
        outline_y=outline["y"],
        corners=[
            CornerOut(number=c.number, letter=c.letter, x=c.x, y=c.y, angle_deg=c.angle_deg)
            for c in corners
        ],
        sections=[
            SectionOut(
                index=s.index,
                name=s.name,
                corner_numbers=list(s.corner_numbers),
                start_ref_m=s.start_ref_m,
                gate_x=s.start_gate.x,
                gate_y=s.start_gate.y,
            )
            for s in sections
        ],
    )


def compare_laps(
    db: Session,
    store: TelemetryStore,
    session: models.F1Session,
    lap_a: tuple[int, int],
    lap_b: tuple[int, int],
) -> LapComparison:
    """Section-by-section time difference between two laps (A minus B)."""
    refs, times = [], []
    for driver_number, lap_number in (lap_a, lap_b):
        lap, participation, driver = _lap(db, session, driver_number, lap_number)
        refs.append(
            LapRefOut(
                driver_number=participation.driver_number,
                driver=driver.acronym,
                team_colour=participation.team_colour,
                lap_number=lap.lap_number,
                lap_time_s=lap.lap_time_s,
            )
        )
        times.append(store.read(session.telemetry_dir, "section_times", driver_number, lap_number))

    a, b = (t.set_index("section_index") for t in times)
    if a.empty or b.empty:
        raise NotFoundError("Section times are only available for valid laps")
    sections = []
    for index in a.index.union(b.index):
        name = a["section_name"].get(index, b["section_name"].get(index, str(index)))
        time_a, time_b = _num(a["section_time_s"].get(index)), _num(b["section_time_s"].get(index))
        delta = time_a - time_b if time_a is not None and time_b is not None else None
        sections.append(
            SectionDelta(
                index=int(index),
                name=name,
                time_a_s=time_a,
                time_b_s=time_b,
                delta_s=delta,
                faster=None if delta is None or delta == 0 else ("a" if delta < 0 else "b"),
                within_uncertainty=delta is not None and abs(delta) < SECTION_TIMING_UNCERTAINTY_S,
            )
        )
    lap_delta = (
        refs[0].lap_time_s - refs[1].lap_time_s
        if refs[0].lap_time_s is not None and refs[1].lap_time_s is not None
        else None
    )
    return LapComparison(
        lap_a=refs[0],
        lap_b=refs[1],
        lap_time_delta_s=lap_delta,
        timing_uncertainty_s=SECTION_TIMING_UNCERTAINTY_S,
        sections=sections,
    )


def _lap(db: Session, session: models.F1Session, driver_number: int, lap_number: int):
    found = repo.get_lap(db, session.id, driver_number, lap_number)
    if found is None:
        raise NotFoundError(f"Lap {lap_number} of car {driver_number} not found")
    return found


def _num(value) -> float | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return float(value)


def _as_list(series: pd.Series) -> list[float | None]:
    values = series.to_numpy(dtype=float)
    return [None if np.isnan(v) else round(float(v), 4) for v in values]
