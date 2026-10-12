"""Lap and track-section segmentation.

Lap starts are taken from the geometric start/finish-line crossing when one is found close to
OpenF1's approximate ``date_start``; the lap end is then ``start + official lap time``. This
keeps lap durations exactly equal to official timing while placing the window precisely on
the track. Laps that start in the pit lane (out-laps) never cross the line and fall back to
``date_start``; they are flagged through ``start_source``.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.integrate import cumulative_trapezoid

from app.telemetry.interpolation import EPOCH, interp_linear, resample, to_seconds
from app.telemetry.schema import POSITION_UNITS_PER_METRE
from app.telemetry.track import Gate, TrackSection, find_crossings

# Lap-to-lap scatter between date_start and the line crossing is below ~0.35 s once the
# (possibly changing) clock offset is accounted for (see _lap_starts).
LAP_START_TOLERANCE_S = 1.0
# Laps in the centred rolling window used to estimate that offset.
OFFSET_WINDOW_LAPS = 9
# Largest plausible offset between the timing and position clocks (observed: up to ~3 s).
MAX_CLOCK_OFFSET_S = 10.0
# Lap end and next lap start may disagree by the line-crossing measurement error.
LAP_OVERLAP_TOLERANCE_S = 0.5
# Measured uncertainty of a timing-gate crossing (line crossing vs official lap times: mean
# absolute error 0.044 s, see docs/01-telemetry-pipeline.md). Section-time differences smaller
# than this are not distinguishable from measurement error.
SECTION_TIMING_UNCERTAINTY_S = 0.05
# A section gate crossing is accepted if it lies within this distance of where the gate is
# expected (scaled from the reference lap).
GATE_DISTANCE_TOLERANCE_M = 300.0


@dataclass
class LapSegmentation:
    samples: pd.DataFrame  # one row per sample, with lap_number / time_s / distance_m
    laps: pd.DataFrame  # one row per lap with timing-window metadata


def segment_laps(samples: pd.DataFrame, laps: pd.DataFrame, start_finish: Gate) -> LapSegmentation:
    """Split one driver's synchronised samples into laps.

    ``samples``: canonical columns incl. ``date``, ``speed_kmh``, ``x``, ``y``.
    ``laps``: ``lap_number``, ``date_start``, ``lap_duration_s`` for the same driver.
    """
    samples = samples.sort_values("date").reset_index(drop=True)
    driver = samples["driver_number"].iloc[0] if len(samples) else np.nan
    t = to_seconds(samples["date"])
    has_xy = samples["x"].notna().to_numpy() & samples["y"].notna().to_numpy()
    crossings = find_crossings(
        t[has_xy],
        samples["x"].to_numpy(float)[has_xy],
        samples["y"].to_numpy(float)[has_xy],
        start_finish,
    )

    laps = laps.sort_values("lap_number").reset_index(drop=True)
    starts, sources = _lap_starts(laps, crossings)
    work = samples.assign(t=t)

    lap_frames, lap_rows = [], []
    for i, lap in laps.iterrows():
        start = starts[i]
        if np.isnan(start):
            continue
        next_start = starts[i + 1] if i + 1 < len(laps) else np.nan
        end = _lap_end(start, lap["lap_duration_s"], next_start)

        row = {
            "lap_number": int(lap["lap_number"]),
            "start_time": EPOCH + pd.to_timedelta(start, unit="s"),
            "start_source": sources[i],
            "n_samples": 0,
            "max_gap_s": np.nan,
            "distance_m": np.nan,
            "sync_error_kmh": np.nan,
        }
        if not np.isnan(end) and end > start:
            frame = _lap_window(work, start, end)
            if len(frame) > 2:
                frame["lap_number"] = int(lap["lap_number"])
                frame["driver_number"] = driver
                lap_frames.append(frame)
                row["n_samples"] = len(frame) - 2  # excluding the interpolated boundaries
                row["max_gap_s"] = float(np.diff(frame["time_s"]).max())
                row["distance_m"] = float(frame["distance_m"].iloc[-1])
                row["sync_error_kmh"] = stream_sync_error(frame)
        lap_rows.append(row)

    lap_samples = pd.concat(lap_frames, ignore_index=True) if lap_frames else pd.DataFrame()
    return LapSegmentation(lap_samples, pd.DataFrame(lap_rows))


def stream_sync_error(lap: pd.DataFrame) -> float:
    """Median |reported speed − speed implied by position changes| over a lap, in km/h.

    Car data and position are separate OpenF1 streams. On consistent data this is ~15-25 km/h
    (speed from 4 Hz positions is noisy); where the streams' timestamps are scrambled relative
    to each other (2026 Hungarian GP, from about one hour into the race) it exceeds 150 km/h.
    """
    lap = lap.dropna(subset=["x", "y", "speed_kmh"]).sort_values("time_s")
    t = lap["time_s"].to_numpy(float)
    if len(t) < 10:
        return np.nan
    dt = np.diff(t)
    ok = dt > 0.05
    if not ok.any():
        return np.nan
    moved = np.hypot(np.diff(lap["x"].to_numpy(float)), np.diff(lap["y"].to_numpy(float)))
    v_position = moved[ok] / POSITION_UNITS_PER_METRE / dt[ok] * 3.6
    v = lap["speed_kmh"].to_numpy(float)
    v_reported = ((v[1:] + v[:-1]) / 2)[ok]
    return float(np.median(np.abs(v_position - v_reported)))


def _lap_end(start: float, duration: float, next_start: float) -> float:
    """End of the lap window.

    Normally ``start + official lap time``. For pit-out laps OpenF1's ``date_start`` is the
    pit exit while ``lap_duration`` is counted from the previous line crossing, so the window
    would overrun into the next lap; it is therefore capped at the next lap's start.
    """
    end = start + float(duration) if pd.notna(duration) else next_start
    if not np.isnan(next_start) and (np.isnan(end) or end > next_start + LAP_OVERLAP_TOLERANCE_S):
        end = next_start
    return end


def _lap_starts(laps: pd.DataFrame, crossings: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """Match each lap to a line crossing near its ``date_start``.

    The offset between OpenF1's timing clock and the position clock is not always constant:
    at the 2026 Hungarian GP it was -0.5 s for the first laps and +2.8 s for the rest of the
    race. The search is therefore centred on ``date_start`` plus a *local* offset: the rolling
    median, over the surrounding laps, of each lap's offset to its nearest crossing. The
    median ignores isolated outliers (pit stops, laps with missing positions) and follows a
    step change once most neighbouring laps agree.
    """
    approx = to_seconds(laps["date_start"])
    starts = approx.copy()
    sources = ["date_start" if not np.isnan(a) else "missing" for a in approx]
    if not crossings.size:
        return starts, sources

    nearest = np.full(len(approx), np.nan)
    for i, a in enumerate(approx):
        if not np.isnan(a):
            offset = crossings[int(np.argmin(np.abs(crossings - a)))] - a
            # During position outages the nearest crossing can be minutes away; such
            # offsets say nothing about the clocks and must not enter the median.
            if abs(offset) <= MAX_CLOCK_OFFSET_S:
                nearest[i] = offset
    local = (
        pd.Series(nearest)
        .rolling(OFFSET_WINDOW_LAPS, center=True, min_periods=1)
        .median()
        .fillna(0.0)
        .to_numpy()
    )
    used: set[int] = set()
    for i, a in enumerate(approx):
        if np.isnan(a):
            continue
        expected = a + local[i]
        j = int(np.argmin(np.abs(crossings - expected)))
        if j not in used and abs(crossings[j] - expected) <= LAP_START_TOLERANCE_S:
            starts[i] = crossings[j]
            sources[i] = "line_crossing"
            used.add(j)  # a crossing starts at most one lap
    return starts, sources


def _lap_window(work: pd.DataFrame, start: float, end: float) -> pd.DataFrame:
    """Samples strictly inside (start, end) plus interpolated samples exactly at both ends."""
    inside = work[(work["t"] > start) & (work["t"] < end)]
    lo = max(0, int(np.searchsorted(work["t"].to_numpy(), start)) - 1)
    hi = int(np.searchsorted(work["t"].to_numpy(), end)) + 1
    context = work.iloc[lo:hi].drop(columns=["date", "driver_number"], errors="ignore")
    boundaries = resample(context, "t", np.array([start, end]))
    frame = (
        pd.concat([boundaries.iloc[[0]], inside, boundaries.iloc[[1]]], ignore_index=True)
        .drop(columns=["date"], errors="ignore")
        .reset_index(drop=True)
    )
    frame["time_s"] = frame["t"] - start
    speed_ms = interp_linear(
        frame["t"].to_numpy(), frame["t"].to_numpy(), frame["speed_kmh"].to_numpy(float) / 3.6
    )
    speed_ms = np.nan_to_num(speed_ms, nan=0.0)
    frame["distance_m"] = cumulative_trapezoid(speed_ms, frame["time_s"], initial=0.0)
    frame["date"] = EPOCH + pd.to_timedelta(frame["t"], unit="s")
    return frame.drop(columns=["t"])


def section_times(
    lap: pd.DataFrame,
    sections: list[TrackSection],
    lap_time_s: float,
    reference_distance_m: float,
) -> pd.DataFrame:
    """Entry/exit time of every section for one lap's samples (``time_s``, ``distance_m``,
    ``x``, ``y``). Sections whose gates are not found get NaN times."""
    t = lap["time_s"].to_numpy(float)
    d = lap["distance_m"].to_numpy(float)
    x, y = lap["x"].to_numpy(float), lap["y"].to_numpy(float)
    ok = ~(np.isnan(x) | np.isnan(y))
    scale = d[-1] / reference_distance_m if reference_distance_m > 0 else 1.0

    gate_times = [0.0]
    for section in sections[1:]:
        found = find_crossings(t[ok], x[ok], y[ok], section.start_gate)
        expected = section.start_ref_m * scale
        if found.size:
            found_d = np.interp(found, t, d)
            k = int(np.argmin(np.abs(found_d - expected)))
            ok_gate = abs(found_d[k] - expected) <= GATE_DISTANCE_TOLERANCE_M
            gate_times.append(float(found[k]) if ok_gate else np.nan)
        else:
            gate_times.append(np.nan)
    gate_times.append(float(lap_time_s))

    rows = []
    for k, section in enumerate(sections):
        t0, t1 = gate_times[k], gate_times[k + 1]
        rows.append(
            {
                "section_index": section.index,
                "section_name": section.name,
                "t_start_s": t0,
                "t_end_s": t1,
                "section_time_s": t1 - t0,
                "d_start_m": float(np.interp(t0, t, d)) if not np.isnan(t0) else np.nan,
                "d_end_m": float(np.interp(t1, t, d)) if not np.isnan(t1) else np.nan,
            }
        )
    return pd.DataFrame(rows)


def assign_sections(lap: pd.DataFrame, times: pd.DataFrame) -> pd.Series:
    """Section index for every sample of a lap, given that lap's ``section_times`` output."""
    starts = times["t_start_s"].to_numpy(float)
    if np.isnan(starts).any():
        return pd.Series(np.nan, index=lap.index)
    idx = np.searchsorted(starts, lap["time_s"].to_numpy(float), side="right") - 1
    return pd.Series(np.clip(idx, 0, len(starts) - 1), index=lap.index, dtype=float)
