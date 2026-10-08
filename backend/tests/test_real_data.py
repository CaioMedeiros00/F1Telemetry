"""Regression tests on a real extract of OpenF1 data (Silverstone 2026 qualifying, car #1).

These pin down behaviour verified during development against official timing:
the line-crossing lap window, the integrated lap distance and in-lap detection.
"""

import pandas as pd
import pytest

from app.ingestion.openf1_source import (
    car_data_to_canonical,
    circuit_from_multiviewer,
    laps_to_canonical,
    location_to_canonical,
)
from app.telemetry.processor import process_session
from tests.fake_openf1 import load_fixture

OFFICIAL_LAP_2_S = 90.186


@pytest.fixture(scope="module")
def processed():
    fx = load_fixture()
    circuit = circuit_from_multiviewer(fx["circuit"], 2, 2026, "Silverstone")
    return process_session(
        car_data_to_canonical(fx["car_data"]),
        location_to_canonical(fx["location"]),
        laps_to_canonical(fx["laps"]),
        circuit,
    ), circuit


def test_push_lap_starts_on_the_line_close_to_date_start(processed):
    result, _ = processed
    lap2 = result.laps.set_index("lap_number").loc[2]
    fx_lap2 = next(lap for lap in load_fixture()["laps"] if lap["lap_number"] == 2)
    offset = (lap2["start_time"] - pd.Timestamp(fx_lap2["date_start"])).total_seconds()

    assert lap2["start_source"] == "line_crossing"
    assert abs(offset) < 0.35  # observed OpenF1 date_start error range
    assert lap2["is_valid"]


def test_push_lap_distance_matches_circuit_length(processed):
    result, circuit = processed
    lap2 = result.laps.set_index("lap_number").loc[2]

    assert lap2["distance_m"] == pytest.approx(circuit.outline_length_m, rel=0.01)


def test_lap_before_pit_out_lap_is_an_in_lap(processed):
    result, _ = processed
    lap3 = result.laps.set_index("lap_number").loc[3]

    assert lap3["is_pit_in_lap"] and not lap3["is_valid"]


def test_sections_partition_the_official_lap_time(processed):
    result, _ = processed
    lap2 = result.section_times[result.section_times["lap_number"] == 2]

    assert len(result.sections) >= 10
    assert lap2["section_time_s"].notna().all()
    assert lap2["section_time_s"].sum() == pytest.approx(OFFICIAL_LAP_2_S, abs=1e-6)
    assert (lap2["section_time_s"] > 0).all()


def test_openf1_sentinels_are_removed_and_brake_scaled():
    car = car_data_to_canonical(load_fixture()["car_data"])

    assert car["throttle_pct"].max() <= 100
    assert set(car["brake"].dropna().unique()) <= {0.0, 1.0}
    assert "drs" not in car.columns  # always null in 2026
