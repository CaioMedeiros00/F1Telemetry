"""Session-level analysis run after telemetry processing.

processed session ─► track status per lap and per section (race control)
                 ─► representative-lap flag
                 ─► corner metrics for every timed section of every valid lap
"""

from dataclasses import dataclass, field

import pandas as pd

from app.analysis.corner_analysis import session_corner_metrics
from app.analysis.lap_analysis import flag_representative
from app.analysis.track_status import (
    StatusPeriod,
    affected_intervals,
    marshal_sector_windows,
    parse_race_control,
    summarise,
)
from app.telemetry.processor import ProcessedSession
from app.telemetry.track import Circuit


@dataclass
class SessionAnalysis:
    laps: pd.DataFrame
    section_times: pd.DataFrame
    section_features: pd.DataFrame
    periods: list[StatusPeriod] = field(default_factory=list)


def analyse_session(
    processed: ProcessedSession,
    circuit: Circuit,
    race_control: pd.DataFrame | None = None,
    session_end: pd.Timestamp | None = None,
) -> SessionAnalysis:
    laps = processed.laps.copy()
    times = processed.section_times.copy()
    samples = processed.samples

    if session_end is None and not samples.empty:
        session_end = samples["date"].max()
    periods = (
        parse_race_control(race_control, session_end)
        if race_control is not None and not race_control.empty
        else []
    )

    by_lap = (
        dict(tuple(samples.groupby(["driver_number", "lap_number"], sort=False)))
        if not samples.empty
        else {}
    )
    lap_status, hits_by_lap = [], {}
    for lap in laps.itertuples():
        start = lap.start_time
        lap_samples = by_lap.get((lap.driver_number, lap.lap_number))
        if pd.isna(start) or lap_samples is None or lap_samples.empty:
            lap_status.append("unknown" if periods else "green")
            continue
        end = start + pd.to_timedelta(float(lap_samples["time_s"].max()), unit="s")
        windows = marshal_sector_windows(
            lap_samples.sort_values("time_s"),
            start,
            circuit.marshal_sectors,
            circuit.outline_length_m,
        )
        hits = affected_intervals(start, end, windows, periods)
        hits_by_lap[(lap.driver_number, lap.lap_number)] = (start, hits)
        lap_status.append(summarise([kind for kind, _, _ in hits]))
    laps["track_status"] = lap_status
    laps["is_representative"] = flag_representative(laps)

    if not times.empty:
        times["track_status"] = [_section_status(row, hits_by_lap) for row in times.itertuples()]

    corner_points = {
        section.index: [(c.x, c.y) for c in circuit.corners if c.number in section.corner_numbers]
        for section in processed.sections
    }
    features = session_corner_metrics(samples, times, corner_points)
    if not features.empty:
        context = laps[["driver_number", "lap_number", "is_representative"]]
        features = features.merge(context, on=["driver_number", "lap_number"], how="left")
        features = features.merge(
            times[["driver_number", "lap_number", "section_index", "track_status"]],
            on=["driver_number", "lap_number", "section_index"],
            how="left",
        )
    return SessionAnalysis(laps, times, features, periods)


def _section_status(row, hits_by_lap) -> str:
    entry = hits_by_lap.get((row.driver_number, row.lap_number))
    if entry is None or pd.isna(row.t_start_s) or pd.isna(row.t_end_s):
        return "green" if entry is None else "unknown"
    start, hits = entry
    s0 = start + pd.to_timedelta(row.t_start_s, unit="s")
    s1 = start + pd.to_timedelta(row.t_end_s, unit="s")
    return summarise([kind for kind, h0, h1 in hits if h0 < s1 and h1 > s0])
