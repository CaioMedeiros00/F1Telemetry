"""Resampling helpers shared by synchronisation, lap segmentation and (later) lap alignment."""

import numpy as np
import pandas as pd

from app.telemetry.schema import LINEAR_CHANNELS, STEP_CHANNELS

EPOCH = pd.Timestamp("1970-01-01", tz="UTC")


def to_seconds(dates: pd.Series) -> np.ndarray:
    """UTC timestamps → float seconds since the epoch (independent of datetime resolution)."""
    return (dates - EPOCH).dt.total_seconds().to_numpy(dtype=float)


def interp_linear(x_new: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Linear interpolation that ignores NaNs in ``y`` and returns NaN outside the data range."""
    mask = ~np.isnan(y)
    if mask.sum() < 2:
        return np.full(len(x_new), np.nan)
    return np.interp(x_new, x[mask], y[mask], left=np.nan, right=np.nan)


def interp_previous(x_new: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Zero-order hold: the most recent value at or before each ``x_new`` (NaN before start)."""
    out = np.full(len(x_new), np.nan)
    if len(x) == 0:
        return out
    idx = np.searchsorted(x, x_new, side="right") - 1
    valid = (idx >= 0) & (x_new <= x[-1])
    out[valid] = y[idx[valid]]
    return out


def resample(samples: pd.DataFrame, x_col: str, x_new: np.ndarray) -> pd.DataFrame:
    """Resample every known channel of ``samples`` (sorted by ``x_col``) at ``x_new``.

    Continuous channels are interpolated linearly, discrete channels use the previous value.
    Columns that are not telemetry channels are not carried over.
    """
    x = samples[x_col].to_numpy(dtype=float)
    out = {x_col: x_new}
    for col in samples.columns:
        if col == x_col:
            continue
        if col in LINEAR_CHANNELS:
            out[col] = interp_linear(x_new, x, samples[col].to_numpy(dtype=float))
        elif col in STEP_CHANNELS:
            out[col] = interp_previous(x_new, x, samples[col].to_numpy(dtype=float))
    return pd.DataFrame(out)
