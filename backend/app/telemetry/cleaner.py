"""Telemetry cleaning: repairs the problems reported by the validator.

Every repair is counted in the returned log so the amount of modified data is always known
(and can be reported). Rules are deliberately conservative: values are only replaced when they
are physically impossible, and gaps are only filled when they are short.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.telemetry.schema import CHANNELS, LINEAR_CHANNELS, STEP_CHANNELS

# Longitudinal acceleration above this magnitude is treated as a sensor glitch. Observed F1
# braking peaks at about -40 m/s^2 (~4 g) in OpenF1 data; 70 m/s^2 leaves a wide margin.
MAX_ABS_ACCEL_MS2 = 70.0
# Gear 0 (neutral) above this speed is a transient during gear shifts, not a real state.
NEUTRAL_MAX_SPEED_KMH = 50.0
# At most this many consecutive missing samples (~1 s at 4 Hz) are filled.
MAX_FILL_SAMPLES = 4


@dataclass
class CleaningResult:
    data: pd.DataFrame
    log: dict[str, int] = field(default_factory=dict)


def clean_telemetry(df: pd.DataFrame) -> CleaningResult:
    log: dict[str, int] = {}
    out = df.copy()

    out["date"] = pd.to_datetime(out["date"], errors="coerce", utc=True, format="ISO8601")
    for col in out.columns:
        if col in CHANNELS and CHANNELS[col].kind != "datetime":
            out[col] = pd.to_numeric(out[col], errors="coerce").astype(float)

    n = len(out)
    out = out.dropna(subset=["date", "driver_number"])
    log["dropped_missing_time_or_driver"] = n - len(out)

    n = len(out)
    out = out.sort_values(["driver_number", "date"], kind="stable")
    out = out.drop_duplicates(["driver_number", "date"], keep="first").reset_index(drop=True)
    log["dropped_duplicate_timestamps"] = n - len(out)

    for col in out.columns:
        spec = CHANNELS.get(col)
        if spec is None or spec.kind == "datetime" or col in ("driver_number", "lap_number"):
            continue
        bad = pd.Series(False, index=out.index)
        if spec.minimum is not None:
            bad |= out[col] < spec.minimum
        if spec.maximum is not None:
            bad |= out[col] > spec.maximum
        log[f"out_of_range_{col}"] = int(bad.sum())
        out.loc[bad, col] = np.nan

    if "speed_kmh" in out.columns:
        spikes = _speed_spikes(out)
        log["speed_spikes"] = int(spikes.sum())
        out.loc[spikes, "speed_kmh"] = np.nan

    if {"gear", "speed_kmh"} <= set(out.columns):
        glitch = (out["gear"] == 0) & (out["speed_kmh"] > NEUTRAL_MAX_SPEED_KMH)
        log["neutral_at_speed"] = int(glitch.sum())
        out.loc[glitch, "gear"] = np.nan

    log["filled_values"] = _fill_short_gaps(out)
    return CleaningResult(out, log)


def _speed_spikes(df: pd.DataFrame) -> pd.Series:
    """Samples whose speed jumps to *and* back from an impossible value (isolated spikes)."""
    grouped = df.groupby("driver_number", sort=False)
    dt = grouped["date"].diff().dt.total_seconds()
    dv = grouped["speed_kmh"].diff() / 3.6
    accel_in = (dv / dt).abs()
    accel_out = accel_in.groupby(df["driver_number"]).shift(-1)
    return (accel_in > MAX_ABS_ACCEL_MS2) & (accel_out > MAX_ABS_ACCEL_MS2)


def _fill_short_gaps(df: pd.DataFrame) -> int:
    """Fill runs of at most MAX_FILL_SAMPLES missing values inside each driver's stream."""
    filled = 0
    for col in df.columns:
        if col not in LINEAR_CHANNELS and col not in STEP_CHANNELS:
            continue
        if col in ("time_s", "distance_m") or df[col].isna().all():
            continue
        before = df[col].isna()
        short = _short_runs(before, df["driver_number"])
        if col in LINEAR_CHANNELS:
            values = df.groupby("driver_number", sort=False)[col].transform(
                lambda s: s.interpolate(limit_area="inside")
            )
        else:
            values = df.groupby("driver_number", sort=False)[col].ffill()
        df.loc[short, col] = values[short]
        filled += int((short & df[col].notna()).sum())
    return filled


def _short_runs(missing: pd.Series, driver: pd.Series) -> pd.Series:
    """Mask of missing values that belong to a run of at most MAX_FILL_SAMPLES."""
    run_id = ((missing != missing.shift()) | (driver != driver.shift())).cumsum()
    run_len = missing.groupby(run_id).transform("size")
    return missing & (run_len <= MAX_FILL_SAMPLES)
