import pandas as pd
import pytest

from app.telemetry.schema import LAP_REQUIRED
from app.telemetry.validator import validate_telemetry


def samples(n: int = 5, **overrides) -> pd.DataFrame:
    data = {
        "date": pd.date_range("2026-07-04 15:00", periods=n, freq="250ms", tz="UTC"),
        "driver_number": [1] * n,
        "speed_kmh": [200.0] * n,
        "throttle_pct": [100.0] * n,
        "brake": [0.0] * n,
        "gear": [7] * n,
        "rpm": [11000.0] * n,
    }
    data.update(overrides)
    return pd.DataFrame(data)


def test_clean_data_has_no_issues() -> None:
    report = validate_telemetry(samples())

    assert report.is_valid
    assert report.issues == []
    assert report.n_rows == 5


def test_missing_required_column_is_an_error() -> None:
    report = validate_telemetry(samples().drop(columns="speed_kmh"))

    assert not report.is_valid
    assert report.count("missing_column", "speed_kmh") == 1


def test_unreadable_values_are_invalid_type_errors() -> None:
    report = validate_telemetry(samples(speed_kmh=[200, "fast", 210, None, 190]))

    assert not report.is_valid
    assert report.count("invalid_type", "speed_kmh") == 1
    assert report.count("missing_values", "speed_kmh") == 1


def test_missing_values_are_warnings_unless_a_required_column_is_empty() -> None:
    partly = validate_telemetry(samples(rpm=[1.0, None, None, 2.0, 3.0]))
    empty = validate_telemetry(samples(rpm=[None] * 5))

    assert partly.is_valid and partly.count("missing_values", "rpm") == 2
    assert not empty.is_valid


@pytest.mark.parametrize(
    ("column", "values", "expected"),
    [
        ("speed_kmh", [200, -5, 450, 100, 100], 2),
        ("throttle_pct", [0, 50, 104, 100, 100], 1),
        ("brake", [0, 1, 1.5, 0, 0], 1),
        ("gear", [1, 2, 9, 3, 4], 1),
    ],
)
def test_impossible_values_are_reported_as_out_of_range(column, values, expected) -> None:
    report = validate_telemetry(samples(**{column: values}))

    assert report.count("out_of_range", column) == expected
    assert report.is_valid  # repairable by the cleaner


def test_duplicate_and_unsorted_timestamps() -> None:
    dates = pd.to_datetime(
        [
            "2026-07-04 15:00:00.0",
            "2026-07-04 15:00:00.5",
            "2026-07-04 15:00:00.5",
            "2026-07-04 15:00:00.25",
            "2026-07-04 15:00:01.0",
        ],
        utc=True,
    )
    report = validate_telemetry(samples(date=dates))

    assert report.count("duplicate_timestamp") == 1
    assert report.count("unsorted_timestamps") == 1


def test_same_timestamp_for_different_drivers_is_not_a_duplicate() -> None:
    df = pd.concat([samples(), samples(driver_number=[2] * 5)])

    assert validate_telemetry(df).count("duplicate_timestamp") == 0


def lap_samples(**overrides) -> pd.DataFrame:
    base = samples(5)
    base["lap_number"] = 3
    base["time_s"] = [0, 0.25, 0.5, 0.75, 1.0]
    base["distance_m"] = [0, 15, 30, 45, 60]
    for name, values in overrides.items():
        base[name] = values
    return base


def test_invalid_lap_numbers_are_errors() -> None:
    report = validate_telemetry(lap_samples(lap_number=[1, 0, 2, 2.5, 3]), LAP_REQUIRED)

    assert not report.is_valid
    assert report.count("out_of_range", "lap_number") == 1
    assert report.count("non_integer", "lap_number") == 1


def test_gaps_within_a_lap_are_reported() -> None:
    dates = pd.to_datetime(
        [
            "2026-07-04 15:00:00.00",
            "2026-07-04 15:00:00.25",
            "2026-07-04 15:00:02.00",
            "2026-07-04 15:00:02.25",
            "2026-07-04 15:00:02.50",
        ],
        utc=True,
    )
    report = validate_telemetry(lap_samples(date=dates), LAP_REQUIRED)

    assert report.count("sample_gap") == 1


def test_missing_values_are_not_counted_as_non_integer() -> None:
    report = validate_telemetry(samples(gear=[1, None, 3, None, 5]))

    assert report.count("non_integer", "gear") == 0
