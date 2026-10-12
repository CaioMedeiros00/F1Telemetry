"""Synthetic telemetry with a known ground truth.

A car drives anticlockwise around a circular track of radius ``RADIUS_M``. Its speed depends
on the position on the circle: ``v(θ) = V_MEAN + V_AMP·cos(3θ)``, giving three "corners" (speed
minima) at θ = π/3, π and 5π/3, and maxima ("straights") at θ = 0, 2π/3 and 4π/3. The
start/finish line is at θ = 0. The motion is integrated finely, then sampled at ~4 Hz like
OpenF1, so exact lap start times, lap times and distances are known.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.telemetry.schema import POSITION_UNITS_PER_METRE
from app.telemetry.track import Circuit, Corner

RADIUS_M = 500.0
V_MEAN, V_AMP = 60.0, 25.0  # m/s
SAMPLE_PERIOD_S = 0.25
T0 = pd.Timestamp("2026-07-04 15:00:00", tz="UTC")
CORNER_ANGLES = (np.pi / 3, np.pi, 5 * np.pi / 3)


@dataclass
class SyntheticSession:
    car: pd.DataFrame
    location: pd.DataFrame
    laps: pd.DataFrame
    circuit: Circuit
    true_starts: dict[int, np.ndarray]  # driver -> absolute lap start times (s since T0)


def speed_at(theta: np.ndarray) -> np.ndarray:
    return V_MEAN + V_AMP * np.cos(3 * theta)


def make_circuit(outline_start_rad: float = 0.0) -> Circuit:
    """``outline_start_rad`` lets the outline begin away from the timing line (θ = 0)."""
    theta = outline_start_rad + np.linspace(0, 2 * np.pi, 720, endpoint=False)
    r = RADIUS_M * POSITION_UNITS_PER_METRE
    corners = [
        Corner(i + 1, "", r * np.cos(a), r * np.sin(a), 90.0, RADIUS_M * a)
        for i, a in enumerate(CORNER_ANGLES)
    ]
    return Circuit(1, 2026, "Synthetic", r * np.cos(theta), r * np.sin(theta), corners)


def make_session(
    n_laps: int = 3,
    drivers: tuple[int, ...] = (1,),
    speed_factor: dict[int, float] | None = None,
    date_start_error_s: float = 0.2,
    outline_start_rad: float = 0.0,
) -> SyntheticSession:
    """Simulate ``n_laps`` full laps per driver, starting slightly before the line."""
    speed_factor = speed_factor or {}
    car_parts, loc_parts, lap_parts, starts = [], [], [], {}
    for k, driver in enumerate(drivers):
        factor = speed_factor.get(driver, 1.0)
        t, theta = _integrate(n_laps, factor)
        crossings = np.interp(2 * np.pi * np.arange(1, n_laps + 2), theta, t)
        starts[driver] = crossings[:-1]

        offset = 0.05 * (k + 1)  # different sampling phase per driver
        t_car = np.arange(offset, t[-1], SAMPLE_PERIOD_S)
        t_loc = np.arange(offset + 0.11, t[-1], SAMPLE_PERIOD_S)
        th_car, th_loc = np.interp(t_car, t, theta), np.interp(t_loc, t, theta)
        v = speed_at(th_car) * factor
        accel = np.gradient(v, t_car)
        car_parts.append(
            pd.DataFrame(
                {
                    "date": T0 + pd.to_timedelta(t_car, unit="s"),
                    "driver_number": driver,
                    "speed_kmh": v * 3.6,
                    "throttle_pct": np.where(accel >= 0, 100.0, 0.0),
                    "brake": np.where(accel < -5, 1.0, 0.0),
                    "gear": np.clip(np.round(v * 3.6 / 40), 1, 8),
                    "rpm": 8000 + 30 * v,
                }
            )
        )
        r = RADIUS_M * POSITION_UNITS_PER_METRE
        loc_parts.append(
            pd.DataFrame(
                {
                    "date": T0 + pd.to_timedelta(t_loc, unit="s"),
                    "driver_number": driver,
                    "x": r * np.cos(th_loc),
                    "y": r * np.sin(th_loc),
                    "z": 0.0,
                }
            )
        )
        lap_parts.append(
            pd.DataFrame(
                {
                    "driver_number": driver,
                    "lap_number": np.arange(1, n_laps + 1),
                    "date_start": T0
                    + pd.to_timedelta(crossings[:-1] + date_start_error_s, unit="s"),
                    "lap_duration_s": np.diff(crossings),
                    "is_pit_out_lap": False,
                }
            )
        )
    return SyntheticSession(
        car=pd.concat(car_parts, ignore_index=True),
        location=pd.concat(loc_parts, ignore_index=True),
        laps=pd.concat(lap_parts, ignore_index=True),
        circuit=make_circuit(outline_start_rad),
        true_starts=starts,
    )


def _integrate(n_laps: int, factor: float) -> tuple[np.ndarray, np.ndarray]:
    """Integrate dθ/dt = v(θ)/R from θ = -0.3 until slightly past the last lap."""
    dt = 0.002
    theta_end = 2 * np.pi * (n_laps + 1) + 0.3
    thetas, theta = [], -0.3
    while theta < theta_end:
        thetas.append(theta)
        theta += speed_at(np.array(theta)) * factor / RADIUS_M * dt
    theta_arr = np.array(thetas)
    return np.arange(len(theta_arr)) * dt, theta_arr
