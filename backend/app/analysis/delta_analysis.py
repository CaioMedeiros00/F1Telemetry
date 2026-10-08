"""Time-gap ("delta") analysis between two laps.

Two laps cannot be compared sample by sample: their samples fall at different places, and their
integrated distances differ by a few metres (different lines, distance drift). Each lap is
therefore mapped onto the **reference distance** of the session using the section gates as
anchors: the distance at which a lap crosses gate *k* is mapped exactly to the gate's reference
distance, and distances in between are scaled linearly. Points on the track then line up at
every gate. If a gate is missing, the lap is scaled proportionally instead.

On a common grid, the time gap is ``t_A(d) − t_B(d)``: positive means A is behind at that point.
The gap at the end of the grid equals the lap-time difference.
"""

import numpy as np
import pandas as pd

GRID_STEP_M = 5.0


def reference_distance(
    lap: pd.DataFrame,
    lap_section_times: pd.DataFrame,
    section_starts_m: list[float],
    reference_length_m: float,
) -> np.ndarray:
    """Each sample's position expressed as distance along the reference lap."""
    d = lap["distance_m"].to_numpy(float)
    lap_end = float(d[-1])
    times = lap_section_times.sort_values("section_index")
    knots_lap = [*times["d_start_m"].tolist(), lap_end]
    knots_ref = [*section_starts_m, reference_length_m]
    usable = (
        len(knots_lap) == len(knots_ref)
        and not np.isnan(knots_lap).any()
        and np.all(np.diff(knots_lap) > 0)
    )
    if not usable:
        return d * (reference_length_m / lap_end)
    return np.interp(d, knots_lap, knots_ref)


def delta_trace(
    lap_a: pd.DataFrame,
    times_a: pd.DataFrame,
    lap_b: pd.DataFrame,
    times_b: pd.DataFrame,
    section_starts_m: list[float],
    reference_length_m: float,
    step_m: float = GRID_STEP_M,
) -> pd.DataFrame:
    """Time of each lap on a common reference-distance grid, and the gap A − B."""
    grid = np.append(np.arange(0.0, reference_length_m, step_m), reference_length_m)
    out = {"distance_ref_m": grid}
    for name, lap, times in (("a", lap_a, times_a), ("b", lap_b, times_b)):
        lap = lap.sort_values("time_s")
        ref = reference_distance(lap, times, section_starts_m, reference_length_m)
        ref = np.maximum.accumulate(ref)  # guard against tiny non-monotonic steps
        out[f"time_{name}_s"] = np.interp(grid, ref, lap["time_s"].to_numpy(float))
        out[f"speed_{name}_kmh"] = np.interp(grid, ref, lap["speed_kmh"].to_numpy(float))
    frame = pd.DataFrame(out)
    frame["delta_s"] = frame["time_a_s"] - frame["time_b_s"]
    return frame
