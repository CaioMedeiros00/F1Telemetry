"""Robustness of lap timing to defects found in real 2026 OpenF1 data."""

import numpy as np
import pandas as pd
import pytest

from app.telemetry.processor import process_session
from app.telemetry.segmentation import stream_sync_error
from tests.synthetic import T0, make_session


def _start_errors(session, processed) -> np.ndarray:
    laps = processed.laps.sort_values("lap_number")
    found = (laps["start_time"] - T0).dt.total_seconds().to_numpy()
    return np.abs(found - session.true_starts[1])


def test_timing_line_is_found_when_the_outline_starts_elsewhere() -> None:
    # Like the Red Bull Ring, where the outline begins ~170 m from the timing line.
    session = make_session(n_laps=6, outline_start_rad=0.35)  # ~175 m along the circle

    processed = process_session(session.car, session.location, session.laps, session.circuit)

    errors = _start_errors(session, processed)
    assert (processed.laps["start_source"] == "line_crossing").all()
    # The calibrated line inherits date_start's systematic bias (+0.2 s here) but is the same
    # place on every lap, so lap windows stay consistent.
    assert errors.max() < 0.25
    assert errors.max() - errors.min() < 0.01


def test_outline_start_is_kept_when_it_agrees_with_timing() -> None:
    session = make_session(n_laps=6)

    processed = process_session(session.car, session.location, session.laps, session.circuit)

    assert _start_errors(session, processed).max() < 0.01


def test_a_step_in_the_clock_offset_is_followed() -> None:
    # Like the 2026 Hungarian GP race: date_start is 0.2 s off at first, then 2.0 s. The race
    # reuses the circuit's line (sections) established in a clean earlier session.
    clean = make_session(n_laps=4)
    sections = process_session(clean.car, clean.location, clean.laps, clean.circuit).sections
    session = make_session(n_laps=20)
    later = session.laps["lap_number"] >= 11
    session.laps.loc[later, "date_start"] += pd.Timedelta(seconds=1.8)

    processed = process_session(
        session.car, session.location, session.laps, session.circuit, sections=sections
    )

    assert (processed.laps["start_source"] == "line_crossing").all()
    assert _start_errors(session, processed).max() < 0.02


@pytest.fixture(scope="module")
def lap():
    session = make_session(n_laps=2)
    processed = process_session(session.car, session.location, session.laps, session.circuit)
    return processed.samples[processed.samples["lap_number"] == 1].sort_values("time_s")


def test_consistent_streams_have_a_small_sync_error(lap) -> None:
    assert stream_sync_error(lap) < 5


def test_scrambled_streams_are_detected(lap) -> None:
    # Speed shifted by a sixth of a lap relative to position: straights read as corners.
    scrambled = lap.copy()
    scrambled["speed_kmh"] = np.roll(lap["speed_kmh"].to_numpy(), len(lap) // 6)

    assert stream_sync_error(scrambled) > 80


def test_a_position_outage_does_not_misassign_old_crossings() -> None:
    # Like the 2026 Monaco GP race: positions stop mid-session while laps continue.
    session = make_session(n_laps=12)
    outage = session.location["date"] > T0 + pd.Timedelta(seconds=session.true_starts[1][5])
    session.location = session.location[~outage]

    processed = process_session(session.car, session.location, session.laps, session.circuit)

    laps = processed.laps.sort_values("lap_number")
    crossed = laps[laps["start_source"] == "line_crossing"]
    assert crossed["start_time"].is_unique
    assert (laps.loc[laps["lap_number"] > 6, "start_source"] == "date_start").all()
    assert (laps.loc[laps["lap_number"] > 6, "n_samples"] > 100).all()  # windows not emptied
