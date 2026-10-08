import numpy as np
import pandas as pd

from app.telemetry.cleaner import MAX_FILL_SAMPLES, clean_telemetry
from tests.test_validator import samples


def test_duplicates_are_dropped_and_rows_sorted() -> None:
    dates = pd.to_datetime(
        [
            "2026-07-04 15:00:00.50",
            "2026-07-04 15:00:00.00",
            "2026-07-04 15:00:00.25",
            "2026-07-04 15:00:00.25",
            "2026-07-04 15:00:00.75",
        ],
        utc=True,
    )
    result = clean_telemetry(samples(date=dates))

    assert result.log["dropped_duplicate_timestamps"] == 1
    assert result.data["date"].is_monotonic_increasing
    assert len(result.data) == 4


def test_out_of_range_values_are_removed_and_short_gaps_filled() -> None:
    result = clean_telemetry(samples(speed_kmh=[200.0, 210.0, 999.0, 230.0, 240.0]))

    assert result.log["out_of_range_speed_kmh"] == 1
    assert result.data["speed_kmh"].iloc[2] == 220.0  # linearly interpolated


def test_isolated_speed_spike_is_removed() -> None:
    # 200 → 300 km/h in 0.25 s is ~111 m/s², then straight back down.
    result = clean_telemetry(samples(speed_kmh=[200.0, 202.0, 300.0, 206.0, 208.0]))

    assert result.log["speed_spikes"] == 1
    assert result.data["speed_kmh"].iloc[2] == 204.0


def test_hard_braking_is_not_mistaken_for_a_spike() -> None:
    # -40 m/s² (≈4 g), as observed in real F1 braking zones.
    speeds = [300.0, 264.0, 228.0, 192.0, 156.0]
    result = clean_telemetry(samples(speed_kmh=speeds))

    assert result.log["speed_spikes"] == 0
    assert result.data["speed_kmh"].tolist() == speeds


def test_neutral_at_speed_holds_previous_gear() -> None:
    result = clean_telemetry(samples(gear=[6, 6, 0, 7, 7]))

    assert result.log["neutral_at_speed"] == 1
    assert result.data["gear"].tolist() == [6, 6, 6, 7, 7]


def test_neutral_when_slow_is_kept() -> None:
    result = clean_telemetry(samples(gear=[1, 0, 0, 1, 1], speed_kmh=[20.0] * 5))

    assert result.data["gear"].tolist() == [1, 0, 0, 1, 1]


def test_long_gaps_are_not_filled() -> None:
    n = MAX_FILL_SAMPLES + 4
    rpm = [10000.0] + [np.nan] * (MAX_FILL_SAMPLES + 1) + [11000.0, 11000.0]
    data = samples(n, rpm=rpm)
    result = clean_telemetry(data)

    assert result.data["rpm"].isna().sum() == MAX_FILL_SAMPLES + 1


def test_gaps_are_not_filled_across_drivers() -> None:
    a = samples(3, throttle_pct=[100.0, 100.0, np.nan])
    b = samples(3, driver_number=[2] * 3, throttle_pct=[np.nan, 0.0, 0.0])
    result = clean_telemetry(pd.concat([a, b], ignore_index=True))

    # Both NaNs sit at the edge of their driver's stream, so neither can be interpolated.
    assert result.data["throttle_pct"].isna().sum() == 2
