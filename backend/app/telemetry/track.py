"""Circuit geometry: start/finish line, corners and track sections.

Timing points are modelled as **gates**: a point on the racing line plus the direction of
travel. A car crosses a gate when its along-track coordinate relative to the gate changes from
negative to positive while it is laterally close to the gate. The crossing time is linearly
interpolated between the two samples either side, giving sub-sample precision (validated
against official lap times: mean absolute error 0.044 s vs 0.134 s using OpenF1's
``date_start``; see docs/00-decisions.md).

Track sections are defined **once per circuit** from a reference lap and stored as physical
gates, so a section covers the same stretch of tarmac for every driver and lap.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.telemetry.schema import POSITION_UNITS_PER_METRE

# Lateral tolerance for a crossing. The track is ~15 m wide and positions are noisy, but other
# parts of the circuit passing nearby must not count as crossings.
GATE_HALF_WIDTH_M = 40.0
# Corners closer than this (apex to apex) are analysed as one complex, e.g. a chicane or
# Silverstone's Maggotts-Becketts-Chapel sequence.
CORNER_MERGE_DISTANCE_M = 150.0


@dataclass(frozen=True)
class Gate:
    x: float
    y: float
    dx: float  # unit vector of the direction of travel
    dy: float

    @classmethod
    def from_points(cls, x0: float, y0: float, x1: float, y1: float) -> "Gate":
        norm = float(np.hypot(x1 - x0, y1 - y0))
        if norm == 0:
            raise ValueError("Cannot build a gate from two identical points")
        return cls(float(x0), float(y0), (x1 - x0) / norm, (y1 - y0) / norm)

    def reversed(self) -> "Gate":
        return Gate(self.x, self.y, -self.dx, -self.dy)


@dataclass(frozen=True)
class Corner:
    number: int
    letter: str
    x: float
    y: float
    angle_deg: float | None = None
    distance_m: float | None = None  # along the reference outline, if known

    @property
    def label(self) -> str:
        return f"T{self.number}{self.letter}"


@dataclass
class Circuit:
    circuit_key: int
    season: int
    short_name: str
    outline_x: np.ndarray
    outline_y: np.ndarray
    corners: list[Corner]
    rotation_deg: float = 0.0
    # Marshal (flag) sectors as (number, start distance along the outline in metres).
    # Yellow flags are shown per marshal sector.
    marshal_sectors: list[tuple[int, float]] = field(default_factory=list)
    start_finish: Gate = field(init=False)

    def __post_init__(self) -> None:
        self.outline_x = np.asarray(self.outline_x, dtype=float)
        self.outline_y = np.asarray(self.outline_y, dtype=float)
        # Outlines start at the start/finish line and follow the racing direction.
        self.start_finish = Gate.from_points(
            self.outline_x[0], self.outline_y[0], self.outline_x[1], self.outline_y[1]
        )

    @property
    def outline_length_m(self) -> float:
        steps = np.hypot(np.diff(self.outline_x), np.diff(self.outline_y))
        return float(steps.sum() / POSITION_UNITS_PER_METRE)


@dataclass(frozen=True)
class TrackSection:
    index: int
    name: str
    corner_numbers: tuple[int, ...]
    start_gate: Gate  # section 0 starts at the start/finish line
    start_ref_m: float  # distance of the start gate along the reference lap


def find_crossings(
    t: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    gate: Gate,
    half_width_m: float = GATE_HALF_WIDTH_M,
) -> np.ndarray:
    """Times at which a trajectory crosses ``gate`` in its direction of travel."""
    along = (x - gate.x) * gate.dx + (y - gate.y) * gate.dy
    across = -(x - gate.x) * gate.dy + (y - gate.y) * gate.dx
    limit = half_width_m * POSITION_UNITS_PER_METRE

    a0, a1 = along[:-1], along[1:]
    near = (np.abs(across[:-1]) < limit) & (np.abs(across[1:]) < limit)
    idx = np.flatnonzero((a0 < 0) & (a1 >= 0) & near)
    if idx.size == 0:
        return np.empty(0)
    frac = -a0[idx] / (a1[idx] - a0[idx])
    return t[idx] + frac * (t[idx + 1] - t[idx])


def orient_to_traffic(gate: Gate, x: np.ndarray, y: np.ndarray) -> Gate:
    """Flip ``gate`` if cars near it actually travel the opposite way (outline order unknown)."""
    limit = GATE_HALF_WIDTH_M * POSITION_UNITS_PER_METRE
    near = np.hypot(x[:-1] - gate.x, y[:-1] - gate.y) < limit
    motion = np.diff(x)[near] * gate.dx + np.diff(y)[near] * gate.dy
    motion = motion[~np.isnan(motion)]
    return gate.reversed() if motion.size and motion.sum() < 0 else gate


def gate_on_outline(px: float, py: float, outline_x: np.ndarray, outline_y: np.ndarray) -> Gate:
    """Gate at the outline point nearest to (px, py), oriented along the outline."""
    i = nearest_index(outline_x, outline_y, px, py)
    n = len(outline_x)
    prev_i, next_i = (i - 1) % n, (i + 1) % n
    direction = Gate.from_points(
        outline_x[prev_i], outline_y[prev_i], outline_x[next_i], outline_y[next_i]
    )
    return Gate(float(outline_x[i]), float(outline_y[i]), direction.dx, direction.dy)


def nearest_index(x: np.ndarray, y: np.ndarray, px: float, py: float) -> int:
    """Index of the trajectory sample closest to point (px, py), ignoring NaN positions."""
    d2 = (x - px) ** 2 + (y - py) ** 2
    return int(np.nanargmin(d2))


def define_sections(
    reference_lap: pd.DataFrame,
    corners: Sequence[Corner],
    start_finish: Gate,
    merge_distance_m: float = CORNER_MERGE_DISTANCE_M,
) -> list[TrackSection]:
    """Split a lap into one section per corner (or corner complex).

    Corners closer than ``merge_distance_m`` along the circuit are grouped, and each corner
    is located on the reference lap by its nearest sample. The boundary between two
    consecutive groups is placed where the reference lap reaches its **maximum speed**
    between them: the end of the acceleration phase and the start of braking. Each section
    therefore contains a braking zone, the
    corner(s) and the following acceleration, and the sections partition the whole lap.

    ``reference_lap`` needs the columns ``distance_m``, ``speed_kmh``, ``x`` and ``y``.
    """
    ref = reference_lap.dropna(subset=["x", "y", "distance_m", "speed_kmh"]).reset_index(drop=True)
    if len(ref) < 10 or not corners:
        raise ValueError("Reference lap needs position data and the circuit needs corners")
    x, y = ref["x"].to_numpy(float), ref["y"].to_numpy(float)
    dist = ref["distance_m"].to_numpy(float)
    speed = ref["speed_kmh"].to_numpy(float)

    # Grouping uses the circuit's own corner distances when available, so which corners form
    # a complex depends only on the layout and not on the reference lap chosen (projecting
    # onto different laps moves corners by metres, enough to flip borderline merges).
    use_layout = all(c.distance_m is not None for c in corners)
    located = sorted(
        ((dist[nearest_index(x, y, c.x, c.y)], c) for c in corners),
        key=lambda item: item[1].distance_m if use_layout else item[0],
    )

    def position(item: tuple[float, Corner]) -> float:
        return item[1].distance_m if use_layout else item[0]

    groups: list[list[tuple[float, Corner]]] = [[located[0]]]
    for item in located[1:]:
        if position(item) - position(groups[-1][-1]) < merge_distance_m:
            groups[-1].append(item)
        else:
            groups.append([item])

    sections = [TrackSection(0, _group_name(groups[0]), _numbers(groups[0]), start_finish, 0.0)]
    for i in range(1, len(groups)):
        lo, hi = groups[i - 1][-1][0], groups[i][0][0]
        between = np.flatnonzero((dist > lo) & (dist < hi))
        if between.size == 0:  # corners on consecutive samples: split halfway
            k = int(np.searchsorted(dist, (lo + hi) / 2))
        else:
            k = int(between[np.argmax(speed[between])])
        k = min(max(k, 1), len(ref) - 2)
        gate = _gate_at(x, y, k)
        sections.append(
            TrackSection(i, _group_name(groups[i]), _numbers(groups[i]), gate, float(dist[k]))
        )
    return sections


def _gate_at(x: np.ndarray, y: np.ndarray, k: int) -> Gate:
    """Gate at sample k, oriented by the nearest neighbours with distinct positions.

    The position feed occasionally repeats a value, so the immediate neighbours can coincide.
    """
    for step in range(1, len(x)):
        lo, hi = max(k - step, 0), min(k + step, len(x) - 1)
        if x[lo] != x[hi] or y[lo] != y[hi]:
            direction = Gate.from_points(x[lo], y[lo], x[hi], y[hi])
            return Gate(float(x[k]), float(y[k]), direction.dx, direction.dy)
    raise ValueError("Reference lap has no movement around the section boundary")


def _numbers(group: list[tuple[float, Corner]]) -> tuple[int, ...]:
    return tuple(c.number for _, c in group)


def _group_name(group: list[tuple[float, Corner]]) -> str:
    first, last = group[0][1], group[-1][1]
    return first.label if len(group) == 1 else f"{first.label}-{last.label}"
