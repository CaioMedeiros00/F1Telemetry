"""End-to-end accuracy of the processing pipeline against synthetic ground truth."""

import numpy as np
import pytest

from app.telemetry.processor import process_session
from tests.synthetic import RADIUS_M, T0, make_session


@pytest.fixture(scope="module")
def synthetic():
    return make_session(n_laps=3, drivers=(1, 2), speed_factor={2: 0.98})


@pytest.fixture(scope="module")
def processed(synthetic):
    return process_session(synthetic.car, synthetic.location, synthetic.laps, synthetic.circuit)


def test_lap_starts_are_found_on_the_line_despite_inaccurate_date_start(synthetic, processed):
    laps = processed.laps
    assert (laps["start_source"] == "line_crossing").all()
    for driver, true_starts in synthetic.true_starts.items():
        driver_laps = laps[laps["driver_number"] == driver].sort_values("lap_number")
        found = (driver_laps["start_time"] - T0).dt.total_seconds().to_numpy()
        # date_start was 0.2 s off; the line crossing must be far more precise.
        assert np.abs(found - true_starts).max() < 0.01


def test_lap_distance_matches_circumference(processed):
    circumference = 2 * np.pi * RADIUS_M
    distances = processed.laps["distance_m"].to_numpy()
    assert np.allclose(distances, circumference, rtol=0.005)
    assert processed.reference_distance_m == pytest.approx(circumference, rel=0.005)


def test_all_laps_valid_and_reference_is_fastest_driver(processed):
    assert processed.laps["is_valid"].all()
    # Driver 1 is 2% faster than driver 2.
    assert processed.reference_lap is not None and processed.reference_lap[0] == 1


def test_one_section_per_corner_with_boundaries_at_speed_maxima(processed):
    names = [s.name for s in processed.sections]
    assert names == ["T1", "T2", "T3"]
    # Speed maxima between corners are at θ = 2π/3 and 4π/3.
    expected = [0.0, RADIUS_M * 2 * np.pi / 3, RADIUS_M * 4 * np.pi / 3]
    actual = [s.start_ref_m for s in processed.sections]
    assert actual == pytest.approx(expected, abs=20)  # one 4 Hz sample ≈ 15-21 m


def test_section_times_sum_to_lap_time(processed):
    totals = processed.section_times.groupby(["driver_number", "lap_number"])[
        "section_time_s"
    ].sum()
    lap_times = processed.laps.set_index(["driver_number", "lap_number"])["lap_duration_s"]
    assert np.allclose(totals, lap_times.loc[totals.index], atol=1e-9)


def test_identical_laps_have_identical_section_times(processed):
    # The synthetic car repeats the same lap, so section times differ only by sampling error.
    driver1 = processed.section_times[processed.section_times["driver_number"] == 1]
    spread = driver1.groupby("section_index")["section_time_s"].agg(lambda s: s.max() - s.min())
    assert (spread < 0.02).all()


def test_slower_driver_is_slower_in_every_section(processed):
    st = processed.section_times
    mean = st.groupby(["driver_number", "section_index"])["section_time_s"].mean().unstack()
    assert (mean.loc[2] > mean.loc[1]).all()


def test_samples_carry_lap_time_distance_and_section(processed):
    samples = processed.samples
    assert {"lap_number", "time_s", "distance_m", "section_index"} <= set(samples.columns)
    assert samples["section_index"].notna().all()
    assert processed.lap_validation.is_valid
