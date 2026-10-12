"""Corner (track-section) metrics.

Every section runs from the maximum-speed point before a corner (or corner complex) to the
maximum-speed point after it (see ``telemetry/track.py``), so it contains braking, the corner
itself and the exit acceleration.

**Apex.** The apex is searched for near the corner itself: within ``APEX_SEARCH_MARGIN_M`` of
the corner's position on the lap (the first to last corner of a complex). If the slowest sample
there is a genuine local minimum, the apex is that minimum, refined with a parabola through it
and its neighbours (the true minimum usually falls between ~4 Hz samples). If not, the corner
is taken without a speed dip, flat out or while still accelerating, as at Silverstone's Abbey
or Club. The apex is then the corner's geometric position and ``has_speed_minimum`` is False.
Without corner positions (e.g. CSV data) the whole section is searched.

Metric definitions:

=========================  ===============================================================
``corner_type``            ``braking`` (brake applied before the apex), ``lift`` (throttle
                           below 90% within 200 m before the apex, no brake) or ``flat``
``has_speed_minimum``      whether the speed has a real dip at the corner
``apex_speed_kmh``         speed at the apex (see above)
``apex_offset_m``          distance from the section start to the apex
``approach_speed_kmh``     maximum speed between the section start and the apex
``entry_speed_kmh``        speed ``ENTRY_OFFSET_M`` before the apex
``exit_speed_kmh``         speed ``EXIT_OFFSET_M`` after the apex
``end_speed_kmh``          speed at the section end (top speed on the following straight)
``brake_used``             whether the brake was applied before the apex
``brake_to_apex_m``        distance from the first brake application to the apex
``braking_time_s``         time with the brake applied before the apex
``max_decel_ms2``          largest deceleration (positive number)
``throttle_pickup_m``      distance after the apex at which throttle first exceeds 10%
``full_throttle_m``        distance after the apex at which throttle first reaches 99%
``exit_accel_ms2``         mean acceleration from the apex to the exit point
``mean_throttle_pct``      time-weighted mean throttle over the section
``min_gear``               lowest gear used
=========================  ===============================================================

The offsets are fixed distances relative to each lap's own apex, so entry and exit are
measured at comparable phases of the corner for every driver. OpenF1 brake data is on/off
only, so braking is described by *where* and *how long*, never by pressure.
"""

from collections.abc import Mapping

import numpy as np
import pandas as pd

from app.telemetry.interpolation import interp_linear, interp_previous
from app.telemetry.track import nearest_index

ENTRY_OFFSET_M = 50.0
EXIT_OFFSET_M = 100.0
APEX_SEARCH_MARGIN_M = 100.0
LIFT_WINDOW_M = 200.0
LIFT_THROTTLE_PCT = 90.0
THROTTLE_PICKUP_PCT = 10.0
FULL_THROTTLE_PCT = 99.0

FEATURE_COLUMNS = (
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

CornerPoints = dict[int, list[tuple[float, float]]]  # section index -> corner (x, y) positions
Window = Mapping[str, np.ndarray]  # channel name -> values, ordered by time

# Channels used by the metrics and how each is interpolated at a section's end points.
WINDOW_CHANNELS = {
    "distance_m": interp_linear,
    "speed_kmh": interp_linear,
    "throttle_pct": interp_linear,
    "brake": interp_previous,
    "gear": interp_previous,
}


def section_window(lap: Window, t_start: float, t_end: float) -> dict[str, np.ndarray]:
    """One section of a lap: samples inside (t_start, t_end) plus interpolated end points.

    Works on plain arrays: a race has ~13,000 section windows, and building a DataFrame for
    each one dominated the analysis time.
    """
    t = lap["time_s"]
    inside = (t > t_start) & (t < t_end)
    ends = np.array([t_start, t_end])
    window = {"time_s": np.concatenate([ends[:1], t[inside], ends[1:]])}
    for name, interpolate in WINDOW_CHANNELS.items():
        edge = interpolate(ends, t, lap[name])
        window[name] = np.concatenate([edge[:1], lap[name][inside], edge[1:]])
    return window


def corner_metrics(
    window: Window | pd.DataFrame, corner_span_m: tuple[float, float] | None = None
) -> dict[str, float]:
    """Metrics for one section window (``time_s``, ``distance_m``, ``speed_kmh``, ...).

    ``corner_span_m`` is the lap distance of the first and last corner in the section.
    """
    t = np.asarray(window["time_s"], dtype=float)
    d = np.asarray(window["distance_m"], dtype=float)
    v = np.asarray(window["speed_kmh"], dtype=float)
    throttle = np.asarray(window["throttle_pct"], dtype=float)
    brake = np.asarray(window["brake"], dtype=float)
    gear = np.asarray(window["gear"], dtype=float)
    ok = ~(np.isnan(t) | np.isnan(d) | np.isnan(v))
    t, d, v, throttle, brake, gear = t[ok], d[ok], v[ok], throttle[ok], brake[ok], gear[ok]
    if len(t) < 4:
        return dict.fromkeys(FEATURE_COLUMNS, np.nan)

    apex_d, apex_v, has_minimum = _apex(d, v, corner_span_m)
    before = d <= apex_d

    on = (np.nan_to_num(brake) >= 0.5) & before
    if on.any():
        j = int(np.argmax(on))
        brake_start = (d[j - 1] + d[j]) / 2 if j > 0 else d[j]
        braking_time = float(np.diff(t)[on[:-1]].sum())
        brake_to_apex = float(apex_d - brake_start)
        corner_type = "braking"
    else:
        braking_time, brake_to_apex = 0.0, np.nan
        lift_zone = before & (d >= apex_d - LIFT_WINDOW_M)
        lifted = lift_zone.any() and np.nanmin(throttle[lift_zone]) < LIFT_THROTTLE_PCT
        corner_type = "lift" if lifted else "flat"

    exit_d = min(apex_d + EXIT_OFFSET_M, d[-1])
    t_apex, t_exit = np.interp([apex_d, exit_d], d, t)
    exit_v = float(np.interp(exit_d, d, v))
    accel = np.gradient(v / 3.6, t)
    duration = t[-1] - t[0]

    return {
        "section_time_s": float(duration),
        "corner_type": corner_type,
        "has_speed_minimum": has_minimum,
        "approach_speed_kmh": float(max(v[before].max(), apex_v)) if before.any() else apex_v,
        "entry_speed_kmh": float(np.interp(max(apex_d - ENTRY_OFFSET_M, d[0]), d, v)),
        "apex_speed_kmh": float(apex_v),
        "apex_offset_m": float(apex_d - d[0]),
        "exit_speed_kmh": exit_v,
        "end_speed_kmh": float(v[-1]),
        "brake_used": bool(on.any()),
        "brake_to_apex_m": brake_to_apex,
        "braking_time_s": braking_time,
        "max_decel_ms2": float(max(0.0, -np.nanmin(accel))),
        "throttle_pickup_m": _first_rise(d, throttle, THROTTLE_PICKUP_PCT, apex_d),
        "full_throttle_m": _first_rise(d, throttle, FULL_THROTTLE_PCT, apex_d),
        "exit_accel_ms2": float((exit_v - apex_v) / 3.6 / (t_exit - t_apex))
        if t_exit > t_apex
        else np.nan,
        "mean_throttle_pct": float(np.trapezoid(np.nan_to_num(throttle), t) / duration)
        if duration > 0
        else np.nan,
        "min_gear": float(np.nanmin(gear)) if not np.isnan(gear).all() else np.nan,
        "n_samples": int(len(t) - 2),
        "max_gap_s": float(np.diff(t).max()),
    }


def lap_corner_metrics(
    lap: pd.DataFrame, lap_section_times: pd.DataFrame, corner_points: CornerPoints | None = None
) -> pd.DataFrame:
    """Metrics for every section of one lap (sections with unknown timing are skipped)."""
    lap = lap.sort_values("time_s")
    spans = _corner_spans(lap, corner_points) if corner_points else {}
    arrays = {name: lap[name].to_numpy(float) for name in ("time_s", *WINDOW_CHANNELS)}
    rows = []
    for s in lap_section_times.itertuples():
        if np.isnan(s.t_start_s) or np.isnan(s.t_end_s):
            continue
        window = section_window(arrays, s.t_start_s, s.t_end_s)
        metrics = corner_metrics(window, spans.get(int(s.section_index)))
        rows.append({"section_index": s.section_index, "section_name": s.section_name, **metrics})
    return pd.DataFrame(rows)


def session_corner_metrics(
    samples: pd.DataFrame, section_times: pd.DataFrame, corner_points: CornerPoints | None = None
) -> pd.DataFrame:
    """Metrics for every timed section of every lap in ``section_times``."""
    if samples.empty or section_times.empty:
        return pd.DataFrame()
    by_lap = dict(tuple(samples.groupby(["driver_number", "lap_number"], sort=False)))
    parts = []
    for (driver, lap_no), times in section_times.groupby(["driver_number", "lap_number"]):
        lap = by_lap.get((driver, lap_no))
        if lap is None:
            continue
        metrics = lap_corner_metrics(lap, times, corner_points)
        if not metrics.empty:
            parts.append(metrics.assign(driver_number=driver, lap_number=lap_no))
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def _corner_spans(lap: pd.DataFrame, corner_points: CornerPoints) -> dict[int, tuple[float, float]]:
    """Lap distance of the first and last corner of each section (nearest-sample position)."""
    x, y = lap["x"].to_numpy(float), lap["y"].to_numpy(float)
    d = lap["distance_m"].to_numpy(float)
    if np.isnan(x).all():
        return {}
    spans = {}
    for index, points in corner_points.items():
        distances = [d[nearest_index(x, y, px, py)] for px, py in points]
        spans[index] = (min(distances), max(distances))
    return spans


def _apex(
    d: np.ndarray, v: np.ndarray, span: tuple[float, float] | None
) -> tuple[float, float, bool]:
    """Apex location, speed, and whether it is a genuine speed minimum."""
    if span is not None:
        lo, hi = span[0] - APEX_SEARCH_MARGIN_M, span[1] + APEX_SEARCH_MARGIN_M
        candidates = np.flatnonzero((d >= lo) & (d <= hi))
    else:
        candidates = np.arange(len(v))
    if candidates.size == 0:
        candidates = np.arange(len(v))
    i = int(candidates[np.argmin(v[candidates])])
    if 0 < i < len(v) - 1 and v[i] < v[i - 1] and v[i] <= v[i + 1]:
        apex_d, apex_v = _refine_minimum(d, v, i)
        return apex_d, apex_v, True
    if span is not None:  # no dip at the corner: use its geometric position
        apex_d = float(np.clip((span[0] + span[1]) / 2, d[0], d[-1]))
        return apex_d, float(np.interp(apex_d, d, v)), False
    return float(d[i]), float(v[i]), False


def _refine_minimum(d: np.ndarray, v: np.ndarray, i: int) -> tuple[float, float]:
    """Vertex of the parabola through samples i-1, i, i+1 (falls back to sample i)."""
    x, y = d[i - 1 : i + 2], v[i - 1 : i + 2]
    if len(np.unique(x)) == 3:
        a, b, c = np.polyfit(x, y, 2)
        if a > 0:
            x_min = -b / (2 * a)
            if x[0] <= x_min <= x[2]:
                return float(x_min), float(min(a * x_min**2 + b * x_min + c, v[i]))
    return float(d[i]), float(v[i])


def _first_rise(d: np.ndarray, y: np.ndarray, threshold: float, origin: float) -> float:
    """Distance after ``origin`` where ``y`` first reaches ``threshold`` (interpolated).

    The search starts at the last sample at or before ``origin``: the apex usually lies
    between two samples, and the crossing may happen inside that interval.
    """
    start = max(int(np.searchsorted(d, origin, side="right")) - 1, 0)
    d, y = d[start:], np.nan_to_num(y[start:])
    if len(d) == 0:
        return np.nan
    if y[0] >= threshold:
        return 0.0
    above = np.flatnonzero(y >= threshold)
    if above.size == 0:
        return np.nan
    k = int(above[0])
    frac = (threshold - y[k - 1]) / (y[k] - y[k - 1]) if y[k] != y[k - 1] else 1.0
    return float(max(d[k - 1] + frac * (d[k] - d[k - 1]) - origin, 0.0))
