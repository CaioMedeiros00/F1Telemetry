"""Telemetry processing pipeline for one session.

    raw car data + location + laps
      → validation → cleaning → synchronisation → lap segmentation
      → lap classification → track-section definition → section timing

The function is pure (DataFrames in, DataFrames out): no network, files or database, so the
whole pipeline can be tested on synthetic data.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.schemas.telemetry import ValidationReport
from app.telemetry.cleaner import clean_telemetry
from app.telemetry.schema import LAP_REQUIRED
from app.telemetry.segmentation import assign_sections, section_times, segment_laps
from app.telemetry.synchroniser import synchronise_position
from app.telemetry.track import Circuit, TrackSection, define_sections, orient_to_traffic
from app.telemetry.validator import validate_telemetry

# A lap whose integrated distance differs from the session's typical lap distance by more
# than this fraction did not follow the circuit, usually because it ended in the pit lane.
# Measured at Silverstone 2026: on-track laps deviate between -0.5% and +1.1%, pit-lane laps
# between -1.7% and -3.2%. This catches in-laps that the "next lap is a pit-out lap" rule
# cannot (a driver's final run of the session has no following lap).
MAX_DISTANCE_DEVIATION = 0.015
# Isolated ~1.1 s gaps occur even on clean push laps (OpenF1 streams at ~4 Hz), so a lap is
# only rejected for longer gaps; shorter ones are kept and reported via ``max_gap_s``.
MAX_LAP_GAP_S = 2.0


class TelemetryValidationError(ValueError):
    def __init__(self, report: ValidationReport):
        super().__init__("Telemetry failed validation")
        self.report = report


@dataclass
class ProcessedSession:
    samples: pd.DataFrame
    laps: pd.DataFrame
    sections: list[TrackSection]
    section_times: pd.DataFrame
    raw_validation: ValidationReport
    lap_validation: ValidationReport
    cleaning_log: dict[str, int] = field(default_factory=dict)
    reference_lap: tuple[int, int] | None = None  # (driver_number, lap_number)
    reference_distance_m: float = float("nan")


def process_session(
    car: pd.DataFrame,
    location: pd.DataFrame,
    laps: pd.DataFrame,
    circuit: Circuit,
    sections: list[TrackSection] | None = None,
) -> ProcessedSession:
    """Run the full pipeline.

    ``laps`` must contain ``driver_number``, ``lap_number``, ``date_start``,
    ``lap_duration_s`` and ``is_pit_out_lap``; extra columns (sector times, tyres) are kept.
    If ``sections`` is None they are derived from the session's fastest valid lap.
    """
    raw_report = validate_telemetry(car)
    if not raw_report.is_valid:
        raise TelemetryValidationError(raw_report)

    cleaned = clean_telemetry(car)
    location = location.dropna(subset=["date", "x", "y"]).drop_duplicates(["driver_number", "date"])
    synced = synchronise_position(cleaned.data, location)
    start_finish = orient_to_traffic(
        circuit.start_finish, synced["x"].to_numpy(float), synced["y"].to_numpy(float)
    )

    sample_parts, lap_parts = [], []
    laps_by_driver = dict(tuple(laps.groupby("driver_number", sort=False)))
    for driver, driver_samples in synced.groupby("driver_number", sort=False):
        driver_laps = laps_by_driver.get(driver)
        if driver_laps is None:
            continue
        seg = segment_laps(driver_samples, driver_laps, start_finish)
        sample_parts.append(seg.samples)
        lap_parts.append(seg.laps.assign(driver_number=driver))

    samples = pd.concat(sample_parts, ignore_index=True) if sample_parts else pd.DataFrame()
    window = pd.concat(lap_parts, ignore_index=True) if lap_parts else pd.DataFrame()
    lap_table = _merge_lap_windows(laps, window)
    reference_distance = _reference_distance(lap_table)
    lap_table["invalid_reason"] = classify_laps(lap_table, reference_distance)
    lap_table["is_valid"] = lap_table["invalid_reason"].isna()

    reference = _fastest_valid_lap(lap_table)
    if sections is None and reference is not None:
        ref_samples = _lap_samples(samples, *reference)
        sections = define_sections(ref_samples, circuit.corners, start_finish)
    sections = sections or []

    times = _all_section_times(samples, lap_table, sections, reference_distance)
    if not samples.empty:
        samples["section_index"] = np.nan
        if not times.empty:
            for (driver, lap_no), lap_times in times.groupby(["driver_number", "lap_number"]):
                mask = (samples["driver_number"] == driver) & (samples["lap_number"] == lap_no)
                samples.loc[mask, "section_index"] = assign_sections(samples[mask], lap_times)

    lap_report = (
        validate_telemetry(samples, LAP_REQUIRED)
        if not samples.empty
        else ValidationReport(n_rows=0)
    )
    return ProcessedSession(
        samples=samples,
        laps=lap_table,
        sections=sections,
        section_times=times,
        raw_validation=raw_report,
        lap_validation=lap_report,
        cleaning_log=cleaned.log,
        reference_lap=reference,
        reference_distance_m=reference_distance,
    )


def flag_pit_in_laps(laps: pd.DataFrame) -> pd.Series:
    """A lap is an in-lap when the driver's next lap starts in the pit lane."""
    ordered = laps.sort_values(["driver_number", "lap_number"])
    next_is_out = ordered.groupby("driver_number")["is_pit_out_lap"].shift(-1)
    same_driver_next = ordered.groupby("driver_number")["lap_number"].shift(-1) == (
        ordered["lap_number"] + 1
    )
    flags = (next_is_out.fillna(False).astype(bool) & same_driver_next).reindex(laps.index)
    return flags.astype(bool)


def classify_laps(laps: pd.DataFrame, reference_distance_m: float) -> pd.Series:
    """Reason a lap is unsuitable for performance analysis, or NaN when it is valid.

    The first matching reason is reported, in order of severity.
    """
    deviation = (laps["distance_m"] / reference_distance_m - 1).abs()
    rules = [
        ("no_lap_time", laps["lap_duration_s"].isna()),
        ("pit_out_lap", laps["is_pit_out_lap"].fillna(False).astype(bool)),
        ("pit_in_lap", laps["is_pit_in_lap"].fillna(False).astype(bool)),
        ("no_telemetry", laps["n_samples"].fillna(0) < 10),
        ("imprecise_start", laps["start_source"] != "line_crossing"),
        ("telemetry_gap", laps["max_gap_s"] > MAX_LAP_GAP_S),
        ("distance_mismatch", deviation > MAX_DISTANCE_DEVIATION),
    ]
    reason = pd.Series(np.nan, index=laps.index, dtype=object)
    for name, mask in reversed(rules):
        reason[mask.fillna(False).astype(bool)] = name
    return reason


def _merge_lap_windows(laps: pd.DataFrame, window: pd.DataFrame) -> pd.DataFrame:
    table = laps.copy()
    table["is_pit_in_lap"] = flag_pit_in_laps(table)
    if window.empty:
        for col in ("start_time", "start_source", "n_samples", "max_gap_s", "distance_m"):
            table[col] = np.nan
        return table
    return table.merge(window, on=["driver_number", "lap_number"], how="left")


def _reference_distance(laps: pd.DataFrame) -> float:
    """Typical lap distance: median over laps that start on the line and avoid the pits."""
    candidates = laps[
        (laps["start_source"] == "line_crossing")
        & laps["lap_duration_s"].notna()
        & ~laps["is_pit_out_lap"].fillna(False).astype(bool)
        & ~laps["is_pit_in_lap"].fillna(False).astype(bool)
    ]
    return float(candidates["distance_m"].median()) if len(candidates) else float("nan")


def _fastest_valid_lap(laps: pd.DataFrame) -> tuple[int, int] | None:
    valid = laps[laps["is_valid"]]
    if valid.empty:
        return None
    best = valid.loc[valid["lap_duration_s"].idxmin()]
    return int(best["driver_number"]), int(best["lap_number"])


def _lap_samples(samples: pd.DataFrame, driver: int, lap_number: int) -> pd.DataFrame:
    mask = (samples["driver_number"] == driver) & (samples["lap_number"] == lap_number)
    return samples[mask]


def _all_section_times(
    samples: pd.DataFrame,
    laps: pd.DataFrame,
    sections: list[TrackSection],
    reference_distance: float,
) -> pd.DataFrame:
    if not sections or samples.empty:
        return pd.DataFrame()
    parts = []
    grouped = dict(tuple(samples.groupby(["driver_number", "lap_number"], sort=False)))
    for lap in laps[laps["is_valid"]].itertuples():
        lap_samples = grouped.get((lap.driver_number, lap.lap_number))
        if lap_samples is None:
            continue
        times = section_times(lap_samples, sections, lap.lap_duration_s, reference_distance)
        parts.append(times.assign(driver_number=lap.driver_number, lap_number=lap.lap_number))
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
