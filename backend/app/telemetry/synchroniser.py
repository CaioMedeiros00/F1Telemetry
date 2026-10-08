"""Synchronisation of position samples onto the car-data timeline.

OpenF1 publishes car data (speed, throttle, ...) and position (x, y, z) as two independent
~4 Hz streams with different timestamps. Car data is used as the master timeline because it
carries the signals analysed later; position is linearly interpolated onto it.
"""

import numpy as np
import pandas as pd

from app.telemetry.interpolation import to_seconds
from app.telemetry.schema import POSITION_COLUMNS

# Position is only interpolated between two position samples at most this far apart;
# otherwise the car could have travelled tens of metres along an unknown path.
MAX_POSITION_GAP_S = 1.0


def synchronise_position(car: pd.DataFrame, location: pd.DataFrame) -> pd.DataFrame:
    """Return ``car`` with x/y/z interpolated at each car-data timestamp (per driver)."""
    parts = []
    loc_by_driver = dict(tuple(location.groupby("driver_number", sort=False)))
    for driver, car_d in car.groupby("driver_number", sort=False):
        car_d = car_d.drop(columns=[c for c in POSITION_COLUMNS if c in car_d.columns])
        loc_d = loc_by_driver.get(driver)
        if loc_d is None or len(loc_d) < 2:
            for col in POSITION_COLUMNS:
                car_d[col] = np.nan
        else:
            car_d = car_d.copy()
            positions = _interpolate_positions(to_seconds(car_d["date"]), loc_d)
            for col, values in positions.items():
                car_d[col] = values
        parts.append(car_d)
    if not parts:
        return car.assign(**{c: np.nan for c in POSITION_COLUMNS})
    return pd.concat(parts, ignore_index=True)


def _interpolate_positions(t_new: np.ndarray, loc: pd.DataFrame) -> dict[str, np.ndarray]:
    loc = loc.sort_values("date").drop_duplicates("date")
    t = to_seconds(loc["date"])
    right = np.clip(np.searchsorted(t, t_new), 1, len(t) - 1)
    span = t[right] - t[right - 1]
    inside = (t_new >= t[0]) & (t_new <= t[-1]) & (span <= MAX_POSITION_GAP_S)

    out = {}
    for col in POSITION_COLUMNS:
        values = np.interp(t_new, t, loc[col].to_numpy(dtype=float))
        values[~inside] = np.nan
        out[col] = values
    return out
