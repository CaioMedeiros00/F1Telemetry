"""Theoretical best lap: the best sectors (or sections) of different laps combined.

Two granularities are computed:

* **Official sectors** (S1-S3): timed by the official system to the millisecond. This is the
  primary estimate.
* **Track sections** (one per corner): finer, but each section boundary is timed to about
  ±0.05 s. Taking the minimum of each of ~13 noisy section times favours laps where the error
  happened to shorten a section, so the section-based figure is biased optimistic. It is
  reported as a finer-grained *indicator* of where time was left, not as an achievable lap.
  Measured at Silverstone 2026 qualifying: the pole-sitter's potential is 0.056 s from
  official sectors but 0.585 s from sections, and the session "ideal lap" from sections is
  1.6 s faster than pole. That gap is mostly selection bias, not real performance.

Only valid laps are used, and a lap contributes only fully timed sectors and sections.
The result is a data-driven potential, not a claim that the combined lap is achievable: the
exit of one sector's best lap and the entry of the next sector's best lap need not match.
"""

import numpy as np
import pandas as pd

SECTOR_COLUMNS = ("sector1_s", "sector2_s", "sector3_s")


def driver_theoretical_best(
    laps: pd.DataFrame, section_times: pd.DataFrame, driver_number: int
) -> dict | None:
    valid = laps[(laps["driver_number"] == driver_number) & laps["is_valid"].astype(bool)]
    valid = valid[valid["lap_duration_s"].notna()]
    if valid.empty:
        return None
    best_lap = valid.loc[valid["lap_duration_s"].idxmin()]

    sectors = []
    for i, column in enumerate(SECTOR_COLUMNS, start=1):
        timed = valid[valid[column].notna()]
        if timed.empty:
            sectors = []
            break
        best = timed.loc[timed[column].idxmin()]
        sectors.append(
            {
                "name": f"S{i}",
                "best_s": float(best[column]),
                "best_lap_number": int(best["lap_number"]),
                "on_best_lap_s": _num(best_lap[column]),
            }
        )

    mine = section_times[section_times["driver_number"] == driver_number]
    mine = mine[mine["lap_number"].isin(valid["lap_number"]) & mine["section_time_s"].notna()]
    best_lap_sections = mine[mine["lap_number"] == best_lap["lap_number"]].set_index(
        "section_index"
    )["section_time_s"]
    sections = []
    for index, group in mine.groupby("section_index"):
        best = group.loc[group["section_time_s"].idxmin()]
        sections.append(
            {
                "name": best["section_name"],
                "best_s": float(best["section_time_s"]),
                "best_lap_number": int(best["lap_number"]),
                "on_best_lap_s": _num(best_lap_sections.get(index)),
            }
        )

    for item in (*sectors, *sections):
        item["gain_s"] = (
            item["on_best_lap_s"] - item["best_s"] if item["on_best_lap_s"] is not None else None
        )
    actual = float(best_lap["lap_duration_s"])
    # Official sector times have millisecond resolution; rounding removes float noise
    # (e.g. -0.000 s potential when the best lap already holds every best sector).
    theo_sectors = round(sum(s["best_s"] for s in sectors), 3) if len(sectors) == 3 else None
    complete_sections = section_times["section_index"].nunique()
    theo_sections = (
        sum(s["best_s"] for s in sections)
        if sections and len(sections) == complete_sections
        else None
    )
    return {
        "driver_number": int(driver_number),
        "best_lap_s": actual,
        "best_lap_number": int(best_lap["lap_number"]),
        "theoretical_sectors_s": theo_sectors,
        "theoretical_sections_s": theo_sections,
        "potential_sectors_s": round(actual - theo_sectors, 3)
        if theo_sectors is not None
        else None,
        "potential_sections_s": actual - theo_sections if theo_sections is not None else None,
        "sectors": sectors,
        "sections": sections,
    }


def session_ideal_lap(laps: pd.DataFrame, section_times: pd.DataFrame) -> dict | None:
    """Best time of each official sector, and of each section, by any driver (valid laps).

    ``ideal_sectors_s`` is the primary figure; ``ideal_sections_s`` inherits the noise bias
    described in the module docstring, which grows with the number of laps compared.
    """
    valid_laps = laps[laps["is_valid"].astype(bool) & laps["lap_duration_s"].notna()]
    if valid_laps.empty:
        return None

    sectors = []
    for i, column in enumerate(SECTOR_COLUMNS, start=1):
        timed = valid_laps[valid_laps[column].notna()]
        if timed.empty:
            sectors = []
            break
        best = timed.loc[timed[column].idxmin()]
        sectors.append(_ideal_item(f"S{i}", best[column], best))

    keys = valid_laps[["driver_number", "lap_number"]]
    timed = section_times.merge(keys, on=["driver_number", "lap_number"])
    timed = timed[timed["section_time_s"].notna()]
    sections = []
    if not timed.empty:
        best = timed.loc[timed.groupby("section_index")["section_time_s"].idxmin()]
        sections = [
            _ideal_item(row["section_name"], row["section_time_s"], row)
            for _, row in best.sort_values("section_index").iterrows()
        ]
    return {
        "ideal_sectors_s": round(sum(s["best_s"] for s in sectors), 3)
        if len(sectors) == 3
        else None,
        "ideal_sections_s": sum(s["best_s"] for s in sections) if sections else None,
        "sectors": sectors,
        "sections": sections,
    }


def _ideal_item(name: str, time_s: float, row: pd.Series) -> dict:
    return {
        "name": name,
        "best_s": float(time_s),
        "driver_number": int(row["driver_number"]),
        "lap_number": int(row["lap_number"]),
    }


def _num(value) -> float | None:
    if value is None or (isinstance(value, float) and np.isnan(value)) or pd.isna(value):
        return None
    return float(value)
