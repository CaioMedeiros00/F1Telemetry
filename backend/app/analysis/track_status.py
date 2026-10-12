"""Track status: which laps (and which parts of them) ran under neutralisation or yellow flags.

Race-control messages are turned into status *periods*:

* ``sc`` / ``vsc``: Safety Car / Virtual Safety Car, track-wide;
* ``red``: red flag, track-wide;
* ``yellow`` / ``double_yellow``: local to one marshal sector.

A lap is affected by a track-wide period if the two overlap in time. It is affected by a local
yellow only if the car was *inside that marshal sector* while the flag was shown. Other cars
passing a yellow elsewhere on the circuit are not slowed by it. This keeps far more race laps
than "any yellow during the lap" would, without admitting laps where the driver had to lift.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

TRACK_WIDE = ("red", "sc", "vsc")
# Severity order used to summarise a lap with one label (most severe first).
SEVERITY = ("red", "sc", "vsc", "double_yellow", "yellow", "green")


@dataclass(frozen=True)
class StatusPeriod:
    kind: str
    start: pd.Timestamp
    end: pd.Timestamp
    marshal_sector: int | None = None  # None = whole track


def parse_race_control(messages: pd.DataFrame, session_end: pd.Timestamp) -> list[StatusPeriod]:
    """Convert race-control messages (canonical columns) into status periods.

    Periods that are never explicitly closed end at ``session_end``.
    """
    periods: list[StatusPeriod] = []
    open_track: dict[str, pd.Timestamp] = {}  # kind -> start
    sc_ending = False
    open_sectors: dict[int, tuple[str, pd.Timestamp]] = {}

    def close_track(kind: str, at: pd.Timestamp) -> None:
        start = open_track.pop(kind, None)
        if start is not None:
            periods.append(StatusPeriod(kind, start, at))

    def close_sector(sector: int, at: pd.Timestamp) -> None:
        if sector in open_sectors:
            kind, start = open_sectors.pop(sector)
            periods.append(StatusPeriod(kind, start, at, sector))

    for m in messages.sort_values("date").itertuples():
        text = str(m.message).upper()
        flag = str(m.flag).upper() if isinstance(m.flag, str) else ""
        scope = str(m.scope).upper() if isinstance(m.scope, str) else ""
        at = m.date

        if m.category == "SafetyCar":
            is_vsc = "VSC" in text or "VIRTUAL" in text
            if "DEPLOYED" in text:
                open_track.setdefault("vsc" if is_vsc else "sc", at)
            elif is_vsc and "ENDING" in text:
                close_track("vsc", at)
            elif not is_vsc and ("IN THIS LAP" in text or "ENDING" in text):
                # The Safety Car period lasts until racing resumes (next green/clear).
                sc_ending = True
            continue

        if m.category == "SessionStatus":
            # A red flag is often only announced as the session being aborted/suspended; a
            # restart or the end of the session also ends any neutralisation still open
            # (2026 Italian GP: SC deployed on lap 3, race aborted, restarted without an
            # "IN THIS LAP" message).
            if any(word in text for word in ("ABORTED", "SUSPENDED", "STOPPED")):
                close_track("sc", at)
                close_track("vsc", at)
                sc_ending = False
                open_track.setdefault("red", at)
            elif any(word in text for word in ("STARTED", "RESUMED", "FINISHED", "ENDED")):
                for kind in ("red", "sc", "vsc"):
                    close_track(kind, at)
                sc_ending = False
            continue

        if flag == "RED":
            open_track.setdefault("red", at)
        elif flag in ("YELLOW", "DOUBLE YELLOW") and scope == "SECTOR" and pd.notna(m.sector):
            kind = "double_yellow" if flag == "DOUBLE YELLOW" else "yellow"
            sector = int(m.sector)
            if sector in open_sectors and open_sectors[sector][0] != kind:
                close_sector(sector, at)  # yellow upgraded/downgraded
            open_sectors.setdefault(sector, (kind, at))
        elif flag == "CLEAR" and scope == "SECTOR" and pd.notna(m.sector):
            close_sector(int(m.sector), at)
        elif flag in ("GREEN", "CLEAR") and scope == "TRACK":
            close_track("red", at)
            if sc_ending:
                close_track("sc", at)
                sc_ending = False
            for sector in list(open_sectors):
                close_sector(sector, at)

    for kind in list(open_track):
        close_track(kind, session_end)
    for sector in list(open_sectors):
        close_sector(sector, session_end)
    return sorted(periods, key=lambda p: p.start)


def marshal_sector_windows(
    lap: pd.DataFrame,
    lap_start: pd.Timestamp,
    marshal_sectors: list[tuple[int, float]],
    outline_length_m: float,
) -> list[tuple[int, pd.Timestamp, pd.Timestamp]]:
    """When the car was inside each marshal sector during one lap: (sector, enter, exit).

    Marshal-sector start distances are measured along the circuit outline; they are scaled to
    this lap's own distance before looking up the times.
    """
    if not marshal_sectors or lap.empty:
        return []
    t = lap["time_s"].to_numpy(float)
    d = lap["distance_m"].to_numpy(float)
    scale = d[-1] / outline_length_m if outline_length_m > 0 else 1.0
    starts = [s * scale for _, s in marshal_sectors] + [d[-1]]
    windows = []
    for k, (number, _) in enumerate(marshal_sectors):
        t_in, t_out = np.interp([starts[k], starts[k + 1]], d, t)
        windows.append(
            (
                number,
                lap_start + pd.to_timedelta(t_in, unit="s"),
                lap_start + pd.to_timedelta(t_out, unit="s"),
            )
        )
    return windows


def affected_intervals(
    lap_start: pd.Timestamp,
    lap_end: pd.Timestamp,
    windows: list[tuple[int, pd.Timestamp, pd.Timestamp]],
    periods: list[StatusPeriod],
) -> list[tuple[str, pd.Timestamp, pd.Timestamp]]:
    """Parts of a lap run under each status: track-wide overlap or car-in-yellow-sector."""
    hits = []
    for p in periods:
        if p.marshal_sector is None:
            start, end = max(p.start, lap_start), min(p.end, lap_end)
            if start < end:
                hits.append((p.kind, start, end))
            continue
        for number, enter, leave in windows:
            if number != p.marshal_sector:
                continue
            start, end = max(p.start, enter), min(p.end, leave)
            if start < end:
                hits.append((p.kind, start, end))
    return hits


def summarise(kinds: list[str]) -> str:
    """The most severe status among ``kinds`` (``green`` if none)."""
    for kind in SEVERITY:
        if kind in kinds:
            return kind
    return "green"
