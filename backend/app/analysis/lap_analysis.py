"""Whole-lap metrics and representative-lap selection."""

import numpy as np
import pandas as pd

# A lap is "representative" of a driver's pace when it is valid, run under green flags and
# within this factor of the driver's best such lap. 107% mirrors the sporting regulations'
# qualifying cut-off and removes cool-down, out-of-sequence and heavily compromised laps.
REPRESENTATIVE_FACTOR = 1.07


def flag_representative(laps: pd.DataFrame) -> pd.Series:
    eligible = laps["is_valid"].astype(bool) & (laps["track_status"] == "green")
    best = laps["lap_duration_s"].where(eligible).groupby(laps["driver_number"]).transform("min")
    return (eligible & (laps["lap_duration_s"] <= best * REPRESENTATIVE_FACTOR)).astype(bool)


def lap_metrics(lap: pd.DataFrame) -> dict[str, float]:
    """Summary metrics for one lap's samples (``time_s``, ``distance_m`` and channels)."""
    lap = lap.sort_values("time_s")
    t = lap["time_s"].to_numpy(float)
    v = lap["speed_kmh"].to_numpy(float)
    throttle = lap["throttle_pct"].to_numpy(float)
    brake = lap["brake"].to_numpy(float)
    gear = lap["gear"].to_numpy(float)
    duration = t[-1] - t[0]
    steps = np.diff(t)
    braking = np.nan_to_num(brake[:-1]) >= 0.5
    gears = gear[~np.isnan(gear)]
    accel = np.gradient(v / 3.6, t)
    return {
        "lap_time_s": float(duration),
        "distance_m": float(lap["distance_m"].iloc[-1]),
        "avg_speed_kmh": float(lap["distance_m"].iloc[-1] / duration * 3.6),
        "max_speed_kmh": float(np.nanmax(v)),
        "min_speed_kmh": float(np.nanmin(v)),
        "full_throttle_pct": float(
            steps[np.nan_to_num(throttle[:-1]) >= 99].sum() / duration * 100
        ),
        "braking_pct": float(steps[braking].sum() / duration * 100),
        "braking_zones": int(np.sum(braking[1:] & ~braking[:-1]) + int(braking[0])),
        "gear_changes": int(np.sum(np.diff(gears) != 0)),
        "max_decel_ms2": float(max(0.0, -np.nanmin(accel))),
        "max_accel_ms2": float(np.nanmax(accel)),
    }
