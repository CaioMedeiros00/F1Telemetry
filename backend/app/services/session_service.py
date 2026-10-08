"""Read-side services for sessions: driver ranking, lap telemetry, track layout, comparison.

All computation for the dashboard happens here; the dashboard only renders the results.
"""

import math

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.analysis.delta_analysis import delta_trace, reference_distance
from app.analysis.lap_analysis import lap_metrics
from app.analysis.theoretical_lap import driver_theoretical_best, session_ideal_lap
from app.database import models
from app.database import repositories as repo
from app.schemas.analysis import (
    CornerMetricsOut,
    CornerOut,
    DeltaTrace,
    DriverSummary,
    IdealItem,
    LapAnalysis,
    LapComparison,
    LapMetricsOut,
    LapRefOut,
    LapTelemetry,
    SectionDelta,
    SectionOut,
    SectorDelta,
    SessionTheoretical,
    TheoreticalBest,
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
    times = store.read(session.telemetry_dir, "section_times", driver_number, lap_number)
    aligned = reference_distance(
        samples, times, _section_starts(db, session), _reference_length(session, samples)
    )
    return LapTelemetry(
        driver_number=participation.driver_number,
        driver=driver.acronym,
        lap_number=lap.lap_number,
        lap_time_s=lap.lap_time_s,
        is_valid=lap.is_valid,
        distance_ref_m=_as_list(pd.Series(aligned)),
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
    refs, times, lap_rows = [], [], []
    for driver_number, lap_number in (lap_a, lap_b):
        lap, participation, driver = _lap(db, session, driver_number, lap_number)
        lap_rows.append(lap)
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
        sectors=_sector_deltas(lap_rows[0], lap_rows[1]),
        trace=_trace(db, store, session, lap_a, lap_b, times),
        corners_a=_corners(store, session, *lap_a),
        corners_b=_corners(store, session, *lap_b),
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


def lap_analysis(
    db: Session,
    store: TelemetryStore,
    session: models.F1Session,
    driver_number: int,
    lap_number: int,
) -> LapAnalysis:
    lap, participation, driver = _lap(db, session, driver_number, lap_number)
    samples = store.read(session.telemetry_dir, "samples", driver_number, lap_number)
    if samples.empty:
        raise NotFoundError("No telemetry for this lap")
    return LapAnalysis(
        driver_number=participation.driver_number,
        driver=driver.acronym,
        lap_number=lap.lap_number,
        track_status=lap.track_status,
        is_representative=lap.is_representative,
        metrics=LapMetricsOut(**lap_metrics(samples)),
        corners=_corners(store, session, driver_number, lap_number),
    )


def theoretical_best(
    db: Session, store: TelemetryStore, session: models.F1Session
) -> SessionTheoretical:
    laps = store.read(session.telemetry_dir, "laps")
    times = store.read(session.telemetry_dir, "section_times")
    acronyms = {p.driver_number: d.acronym for _, p, d in repo.list_laps(db, session.id)}
    drivers = []
    for number in sorted(laps["driver_number"].unique()):
        result = driver_theoretical_best(laps, times, int(number))
        if result is not None:
            drivers.append(TheoreticalBest(driver=acronyms.get(int(number), str(number)), **result))
    drivers.sort(key=lambda d: d.best_lap_s)
    ideal = session_ideal_lap(laps, times) if not times.empty else None
    ideal = ideal or {
        "ideal_sectors_s": None,
        "ideal_sections_s": None,
        "sectors": [],
        "sections": [],
    }

    def items(key: str) -> list[IdealItem]:
        return [IdealItem(driver=acronyms.get(i["driver_number"], ""), **i) for i in ideal[key]]

    return SessionTheoretical(
        fastest_lap_s=drivers[0].best_lap_s if drivers else None,
        ideal_sectors_s=ideal["ideal_sectors_s"],
        ideal_sections_s=ideal["ideal_sections_s"],
        ideal_sectors=items("sectors"),
        ideal_sections=items("sections"),
        drivers=drivers,
    )


def _sector_deltas(lap_a: models.Lap, lap_b: models.Lap) -> list[SectorDelta]:
    out = []
    for i, column in enumerate(("sector1_s", "sector2_s", "sector3_s"), start=1):
        a, b = getattr(lap_a, column), getattr(lap_b, column)
        delta = a - b if a is not None and b is not None else None
        out.append(SectorDelta(name=f"S{i}", time_a_s=a, time_b_s=b, delta_s=delta))
    return out


def _trace(db, store, session, lap_a, lap_b, times) -> DeltaTrace:
    samples = [store.read(session.telemetry_dir, "samples", d, n) for d, n in (lap_a, lap_b)]
    trace = delta_trace(
        samples[0],
        times[0],
        samples[1],
        times[1],
        _section_starts(db, session),
        _reference_length(session, samples[0]),
    )
    return DeltaTrace(
        distance_ref_m=_rounded(trace["distance_ref_m"]),
        delta_s=_rounded(trace["delta_s"]),
        speed_a_kmh=_rounded(trace["speed_a_kmh"]),
        speed_b_kmh=_rounded(trace["speed_b_kmh"]),
    )


def _corners(
    store: TelemetryStore, session: models.F1Session, driver_number: int, lap_number: int
) -> list[CornerMetricsOut]:
    try:
        features = store.read(session.telemetry_dir, "section_features", driver_number, lap_number)
    except FileNotFoundError:  # session processed before Phase 3
        return []
    rows = []
    for record in features.sort_values("section_index").to_dict("records"):
        values = {}
        for name in CornerMetricsOut.model_fields:
            value = record.get(name)
            if name in ("section_name", "track_status", "corner_type"):
                values[name] = value if isinstance(value, str) else None
            elif name in ("brake_used", "has_speed_minimum"):
                values[name] = None if value is None or pd.isna(value) else bool(value)
            else:
                values[name] = _num(value)
        values["section_index"] = int(record["section_index"])
        rows.append(CornerMetricsOut(**values))
    return rows


def _section_starts(db: Session, session: models.F1Session) -> list[float]:
    meeting = session.meeting
    return [s.start_ref_m for s in repo.load_sections(db, meeting.circuit_id, meeting.season)]


def _reference_length(session: models.F1Session, samples: pd.DataFrame) -> float:
    if session.reference_distance_m:
        return float(session.reference_distance_m)
    return float(samples["distance_m"].max())


def _rounded(values) -> list[float]:
    return [round(float(v), 4) for v in values]
