import numpy as np
import pandas as pd
import pytest

from app.telemetry.interpolation import interp_previous, resample
from app.telemetry.processor import classify_laps, flag_pit_in_laps
from app.telemetry.segmentation import _lap_end, segment_laps
from app.telemetry.synchroniser import synchronise_position
from app.telemetry.track import Corner, Gate, define_sections, find_crossings, orient_to_traffic
from tests.synthetic import make_session

# --- interpolation -------------------------------------------------------------------------


def test_interp_previous_holds_last_value() -> None:
    out = interp_previous(
        np.array([-1.0, 0.0, 0.5, 1.0, 2.5]),
        np.array([0.0, 1.0, 2.0]),
        np.array([10.0, 20.0, 30.0]),
    )

    assert np.isnan(out[0])
    assert out[1:4].tolist() == [10.0, 10.0, 20.0]
    assert np.isnan(out[4])


def test_resample_interpolates_continuous_and_holds_discrete_channels() -> None:
    df = pd.DataFrame({"t": [0.0, 1.0], "speed_kmh": [100.0, 200.0], "gear": [3.0, 4.0]})

    out = resample(df, "t", np.array([0.5]))

    assert out["speed_kmh"].iloc[0] == 150.0
    assert out["gear"].iloc[0] == 3.0


# --- synchronisation -----------------------------------------------------------------------


def _dates(seconds):
    return pd.Timestamp("2026-07-04", tz="UTC") + pd.to_timedelta(seconds, unit="s")


def test_positions_are_interpolated_onto_car_timestamps() -> None:
    car = pd.DataFrame({"date": _dates([0.5, 1.5]), "driver_number": 1, "speed_kmh": 100.0})
    loc = pd.DataFrame(
        {
            "date": _dates([0.0, 1.0, 2.0]),
            "driver_number": 1,
            "x": [0.0, 10.0, 20.0],
            "y": [0.0, 0.0, 0.0],
            "z": 0.0,
        }
    )

    out = synchronise_position(car, loc)

    assert out["x"].tolist() == [5.0, 15.0]


def test_positions_are_not_invented_across_long_gaps() -> None:
    car = pd.DataFrame({"date": _dates([0.5, 3.0]), "driver_number": 1, "speed_kmh": 100.0})
    loc = pd.DataFrame(
        {
            "date": _dates([0.0, 1.0, 5.0]),
            "driver_number": 1,
            "x": [0.0, 10.0, 50.0],
            "y": 0.0,
            "z": 0.0,
        }
    )

    out = synchronise_position(car, loc)

    assert out["x"].iloc[0] == 5.0
    assert np.isnan(out["x"].iloc[1])


# --- gates ---------------------------------------------------------------------------------


def test_gate_crossing_time_is_interpolated() -> None:
    gate = Gate(0.0, 0.0, 1.0, 0.0)
    t = np.array([0.0, 1.0, 2.0])
    x = np.array([-30.0, 10.0, 50.0])  # crosses x=0 a quarter of the way through 0-1 s

    assert find_crossings(t, x, np.zeros(3), gate).tolist() == [0.75]


def test_crossings_in_the_wrong_direction_or_far_away_are_ignored() -> None:
    gate = Gate(0.0, 0.0, 1.0, 0.0)
    t = np.array([0.0, 1.0])

    backwards = find_crossings(t, np.array([10.0, -10.0]), np.zeros(2), gate)
    far_away = find_crossings(t, np.array([-10.0, 10.0]), np.full(2, 1000.0), gate)  # 100 m

    assert backwards.size == 0 and far_away.size == 0


def test_gate_is_flipped_to_match_traffic() -> None:
    gate = Gate(0.0, 0.0, 1.0, 0.0)
    x = np.array([30.0, 10.0, -10.0, -30.0])

    assert orient_to_traffic(gate, x, np.zeros(4)).dx == -1.0


def test_gate_needs_two_distinct_points() -> None:
    with pytest.raises(ValueError):
        Gate.from_points(1.0, 1.0, 1.0, 1.0)


# --- sections ------------------------------------------------------------------------------


def _straight_reference_lap() -> pd.DataFrame:
    distance = np.arange(0.0, 1001.0, 10.0)
    speed = 200 + 100 * np.sin(distance / 1000 * 4 * np.pi)  # maxima at 125 m and 625 m
    return pd.DataFrame({"distance_m": distance, "speed_kmh": speed, "x": distance * 10, "y": 0.0})


def test_corners_close_together_are_merged_into_one_section() -> None:
    corners = [
        Corner(1, "", 3000.0, 0.0, distance_m=300.0),
        Corner(2, "", 3800.0, 0.0, distance_m=380.0),  # 80 m after T1: same complex
        Corner(3, "", 8000.0, 0.0, distance_m=800.0),
    ]

    sections = define_sections(_straight_reference_lap(), corners, Gate(0, 0, 1, 0))

    assert [s.name for s in sections] == ["T1-T2", "T3"]
    assert sections[1].corner_numbers == (3,)
    # Boundary at the speed maximum between T2 (380 m) and T3 (800 m), i.e. 625 m.
    assert sections[1].start_ref_m == pytest.approx(630.0, abs=10)


# --- lap windows ---------------------------------------------------------------------------


def test_pit_out_lap_window_is_capped_at_next_lap_start() -> None:
    # date_start = pit exit at 100 s, but the official time counts from the previous lap end.
    assert _lap_end(100.0, 463.0, 238.0) == 238.0
    assert _lap_end(100.0, 90.0, 190.1) == 190.0
    assert _lap_end(100.0, float("nan"), 200.0) == 200.0


def test_lap_without_line_crossing_falls_back_to_date_start() -> None:
    session = make_session(n_laps=2)
    samples = synchronise_position(session.car, session.location)
    far_gate = Gate(1e6, 1e6, 1.0, 0.0)  # never crossed

    seg = segment_laps(samples, session.laps, far_gate)

    assert (seg.laps["start_source"] == "date_start").all()


# --- lap classification --------------------------------------------------------------------


def test_in_lap_is_the_lap_before_a_pit_out_lap() -> None:
    laps = pd.DataFrame(
        {
            "driver_number": [1, 1, 1, 2],
            "lap_number": [1, 2, 3, 1],
            "is_pit_out_lap": [False, False, True, False],
        }
    )

    assert flag_pit_in_laps(laps).tolist() == [False, True, False, False]


def test_lap_classification_reasons() -> None:
    laps = pd.DataFrame(
        {
            "lap_duration_s": [90.0, np.nan, 90.0, 90.0, 90.0, 90.0],
            "is_pit_out_lap": [False, False, True, False, False, False],
            "is_pit_in_lap": [False] * 6,
            "n_samples": [350] * 6,
            "start_source": ["line_crossing"] * 3 + ["date_start"] + ["line_crossing"] * 2,
            "max_gap_s": [0.9, 0.9, 0.9, 0.9, 2.5, 0.9],
            "distance_m": [5830.0, 5830.0, 5830.0, 5830.0, 5830.0, 5660.0],
            "sync_error_kmh": [20.0] * 6,
        }
    )

    reasons = classify_laps(laps, reference_distance_m=5830.0).tolist()

    assert pd.isna(reasons[0])
    assert reasons[1:] == [
        "no_lap_time",
        "pit_out_lap",
        "imprecise_start",
        "telemetry_gap",
        "distance_mismatch",
    ]
