"""Corner metrics, time-gap trace, theoretical best and lap metrics against known answers."""

import numpy as np
import pandas as pd
import pytest

from app.analysis.corner_analysis import corner_metrics, session_corner_metrics
from app.analysis.delta_analysis import delta_trace, reference_distance
from app.analysis.lap_analysis import flag_representative, lap_metrics
from app.analysis.theoretical_lap import driver_theoretical_best, session_ideal_lap
from app.telemetry.processor import process_session
from tests.synthetic import V_AMP, V_MEAN, make_session


@pytest.fixture(scope="module")
def processed():
    s = make_session(n_laps=3, drivers=(1, 2), speed_factor={2: 0.98})
    return process_session(s.car, s.location, s.laps, s.circuit)


def _lap(processed, driver, lap):
    samples = processed.samples
    lap_samples = samples[(samples.driver_number == driver) & (samples.lap_number == lap)]
    times = processed.section_times
    lap_times = times[(times.driver_number == driver) & (times.lap_number == lap)]
    return lap_samples, lap_times


# --- corner metrics --------------------------------------------------------------------------


def test_apex_speed_matches_the_true_minimum(processed) -> None:
    features = session_corner_metrics(processed.samples, processed.section_times)
    driver1 = features[features.driver_number == 1]
    true_min_kmh = (V_MEAN - V_AMP) * 3.6  # 126 km/h

    assert len(driver1) == 9  # 3 laps x 3 corners
    assert driver1["apex_speed_kmh"].to_numpy() == pytest.approx(true_min_kmh, abs=0.5)


def test_corner_phases_are_ordered(processed) -> None:
    f = session_corner_metrics(processed.samples, processed.section_times)

    assert (f["approach_speed_kmh"] > f["entry_speed_kmh"]).all()
    assert (f["entry_speed_kmh"] > f["apex_speed_kmh"]).all()
    assert (f["exit_speed_kmh"] > f["apex_speed_kmh"]).all()
    assert (f["end_speed_kmh"] > f["exit_speed_kmh"]).all()
    assert f["brake_used"].all() and (f["brake_to_apex_m"] > 0).all()
    assert (f["exit_accel_ms2"] > 0).all() and (f["max_decel_ms2"] > 0).all()


def test_apex_is_in_the_middle_of_a_symmetric_section(processed) -> None:
    # Sections run from one speed maximum to the next; the synthetic corner is symmetric,
    # so its apex lies halfway (≈ 523.6 m into a 1047 m section).
    f = session_corner_metrics(processed.samples, processed.section_times)
    middle = f[f.section_index == 1]

    assert middle["apex_offset_m"].to_numpy() == pytest.approx(523.6, abs=10)


def test_throttle_pickup_comes_before_full_throttle() -> None:
    d = np.arange(0.0, 400.0, 20.0)
    v = 200 - 100 * np.exp(-(((d - 200) / 60) ** 2))
    throttle = np.clip((d - 200) * 1.0, 0, 100)
    window = pd.DataFrame(
        {
            "time_s": d / 50,
            "distance_m": d,
            "speed_kmh": v,
            "throttle_pct": throttle,
            "brake": 0.0,
            "gear": 4.0,
        }
    )

    m = corner_metrics(window)

    assert m["throttle_pickup_m"] == pytest.approx(10.0, abs=1)
    assert m["full_throttle_m"] == pytest.approx(99.0, abs=1)
    assert not m["brake_used"] and np.isnan(m["brake_to_apex_m"])


# --- time gap --------------------------------------------------------------------------------


def test_reference_distance_maps_gates_exactly(processed) -> None:
    lap, times = _lap(processed, 2, 2)
    starts = [s.start_ref_m for s in processed.sections]
    ref = reference_distance(lap.sort_values("time_s"), times, starts, 3141.6)

    gate_times = times.sort_values("section_index")["t_start_s"].to_numpy()
    mapped = np.interp(gate_times, lap.sort_values("time_s")["time_s"], ref)
    assert mapped == pytest.approx(starts, abs=0.01)  # 1 cm
    assert ref[-1] == pytest.approx(3141.6)


def test_gap_grows_steadily_when_one_car_is_uniformly_faster(processed) -> None:
    a, ta = _lap(processed, 1, 2)
    b, tb = _lap(processed, 2, 2)
    starts = [s.start_ref_m for s in processed.sections]
    trace = delta_trace(a, ta, b, tb, starts, processed.reference_distance_m)
    lap_a = processed.laps.query("driver_number == 1 and lap_number == 2").lap_duration_s.item()
    lap_b = processed.laps.query("driver_number == 2 and lap_number == 2").lap_duration_s.item()

    assert trace["delta_s"].iloc[0] == pytest.approx(0, abs=1e-9)
    assert trace["delta_s"].iloc[-1] == pytest.approx(lap_a - lap_b, abs=1e-6)
    # A is 2% faster everywhere, so it only ever gains time (allowing sampling noise).
    assert (np.diff(trace["delta_s"]) < 0.005).all()


def test_identical_laps_have_zero_gap(processed) -> None:
    a, ta = _lap(processed, 1, 2)
    trace = delta_trace(a, ta, a, ta, [s.start_ref_m for s in processed.sections], 3141.6)

    assert np.abs(trace["delta_s"]).max() == 0


# --- theoretical best ------------------------------------------------------------------------


def _theory_inputs():
    laps = pd.DataFrame(
        {
            "driver_number": [1, 1, 1, 2],
            "lap_number": [1, 2, 3, 1],
            "lap_duration_s": [90.0, 90.5, 95.0, 91.0],
            "sector1_s": [30.0, 29.8, 31.0, 30.5],
            "sector2_s": [30.0, 30.2, 29.9, 30.5],
            "sector3_s": [30.0, 30.5, 34.1, 30.0],
            "is_valid": [True, True, True, True],
        }
    )
    rows = []
    for driver, lap, times in [
        (1, 1, (45.0, 45.0)),
        (1, 2, (44.8, 45.7)),
        (1, 3, (47.0, 48.0)),
        (2, 1, (46.0, 45.0)),
    ]:
        for k, t in enumerate(times):
            rows.append(
                {
                    "driver_number": driver,
                    "lap_number": lap,
                    "section_index": k,
                    "section_name": f"T{k + 1}",
                    "section_time_s": t,
                }
            )
    return laps, pd.DataFrame(rows)


def test_theoretical_best_from_sectors_and_sections() -> None:
    laps, sections = _theory_inputs()

    result = driver_theoretical_best(laps, sections, 1)

    assert result["best_lap_s"] == 90.0 and result["best_lap_number"] == 1
    assert result["theoretical_sectors_s"] == pytest.approx(29.8 + 29.9 + 30.0)
    assert result["potential_sectors_s"] == pytest.approx(0.3)
    assert [s["gain_s"] for s in result["sectors"]] == pytest.approx([0.2, 0.1, 0.0])
    assert result["theoretical_sections_s"] == pytest.approx(44.8 + 45.0)
    assert [s["best_lap_number"] for s in result["sections"]] == [2, 1]


def test_invalid_laps_do_not_count_towards_theoretical_best() -> None:
    laps, sections = _theory_inputs()
    laps.loc[laps.lap_number == 2, "is_valid"] = False

    result = driver_theoretical_best(laps, sections, 1)

    assert result["sectors"][0]["best_s"] == 30.0


def test_session_ideal_lap_takes_each_section_from_any_driver() -> None:
    laps, sections = _theory_inputs()

    ideal = session_ideal_lap(laps, sections)

    assert ideal["ideal_sectors_s"] == pytest.approx(29.8 + 29.9 + 30.0)
    assert [s["lap_number"] for s in ideal["sectors"]] == [2, 3, 1]
    assert ideal["ideal_sections_s"] == pytest.approx(44.8 + 45.0)
    assert [s["driver_number"] for s in ideal["sections"]] == [1, 1]


# --- lap level -------------------------------------------------------------------------------


def test_representative_laps_exclude_slow_and_non_green_laps() -> None:
    laps = pd.DataFrame(
        {
            "driver_number": [1, 1, 1, 1],
            "lap_duration_s": [90.0, 95.0, 97.0, 89.0],
            "is_valid": [True, True, True, True],
            "track_status": ["green", "green", "green", "sc"],
        }
    )

    # Best green lap is 90.0 s → cut-off 96.3 s; the 89.0 s lap ran under the Safety Car.
    assert flag_representative(laps).tolist() == [True, True, False, False]


def test_lap_metrics_on_synthetic_lap(processed) -> None:
    lap, _ = _lap(processed, 1, 2)

    m = lap_metrics(lap)

    assert m["max_speed_kmh"] == pytest.approx((V_MEAN + V_AMP) * 3.6, abs=1)
    assert m["min_speed_kmh"] == pytest.approx((V_MEAN - V_AMP) * 3.6, abs=2)
    assert m["braking_zones"] == 3
    assert 0 < m["braking_pct"] < 100 and 0 < m["full_throttle_pct"] < 100
