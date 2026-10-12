import pandas as pd
import pytest
from sqlalchemy.orm import Session

from app.analysis.track_status import (
    StatusPeriod,
    affected_intervals,
    marshal_sector_windows,
    parse_race_control,
    summarise,
)
from app.services.ingestion_service import ingest_session
from app.storage.telemetry_store import TelemetryStore
from tests.fake_openf1 import FakeOpenF1Client

T0 = pd.Timestamp("2026-07-05 14:00:00", tz="UTC")
END = T0 + pd.Timedelta(hours=2)


def at(seconds: float) -> pd.Timestamp:
    return T0 + pd.Timedelta(seconds=seconds)


def messages(*rows) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "date": at(t),
                "category": cat,
                "flag": flag,
                "scope": scope,
                "sector": sector,
                "message": msg,
                "lap_number": 1,
            }
            for t, cat, flag, scope, sector, msg in rows
        ]
    )


def test_vsc_period_runs_from_deployed_to_ending() -> None:
    periods = parse_race_control(
        messages(
            (100, "SafetyCar", None, None, None, "VSC DEPLOYED"),
            (160, "SafetyCar", None, None, None, "VSC ENDING"),
        ),
        END,
    )

    assert periods == [StatusPeriod("vsc", at(100), at(160))]


def test_safety_car_lasts_until_track_goes_green_after_in_this_lap() -> None:
    periods = parse_race_control(
        messages(
            (100, "SafetyCar", None, None, None, "SAFETY CAR DEPLOYED"),
            (150, "Flag", "CLEAR", "Track", None, "TRACK CLEAR"),  # SC still out
            (300, "SafetyCar", None, None, None, "SAFETY CAR IN THIS LAP"),
            (390, "Flag", "GREEN", "Track", None, "GREEN LIGHT"),
        ),
        END,
    )

    assert periods == [StatusPeriod("sc", at(100), at(390))]


def test_red_flag_and_unclosed_periods() -> None:
    periods = parse_race_control(
        messages(
            (10, "Flag", "RED", "Track", None, "RED FLAG"),
            (70, "Flag", "GREEN", "Track", None, "GREEN LIGHT"),
            (90, "Flag", "YELLOW", "Sector", 4, "YELLOW IN TRACK SECTOR 4"),
        ),
        END,
    )

    assert periods == [StatusPeriod("red", at(10), at(70)), StatusPeriod("yellow", at(90), END, 4)]


def test_aborted_session_ends_safety_car_and_starts_red_flag() -> None:
    # Pattern of the 2026 Italian GP: SC, race aborted, restart without "SC IN THIS LAP".
    periods = parse_race_control(
        messages(
            (100, "SafetyCar", None, None, None, "SAFETY CAR DEPLOYED"),
            (150, "SessionStatus", None, None, None, "SESSION ABORTED"),
            (250, "Flag", "CLEAR", "Track", None, "TRACK CLEAR"),
            (2000, "SessionStatus", None, None, None, "SESSION STARTED"),
        ),
        END,
    )

    assert periods == [StatusPeriod("sc", at(100), at(150)), StatusPeriod("red", at(150), at(250))]


def test_yellow_upgraded_to_double_yellow_splits_the_period() -> None:
    periods = parse_race_control(
        messages(
            (10, "Flag", "YELLOW", "Sector", 3, "YELLOW"),
            (20, "Flag", "DOUBLE YELLOW", "Sector", 3, "DOUBLE YELLOW"),
            (30, "Flag", "CLEAR", "Sector", 3, "CLEAR"),
        ),
        END,
    )

    assert [(p.kind, p.start, p.end) for p in periods] == [
        ("yellow", at(10), at(20)),
        ("double_yellow", at(20), at(30)),
    ]


def _straight_lap() -> pd.DataFrame:
    # 1000 m at a constant 50 m/s: 20 s.
    return pd.DataFrame({"time_s": [0.0, 10.0, 20.0], "distance_m": [0.0, 500.0, 1000.0]})


def test_marshal_sector_windows_scale_to_the_lap() -> None:
    windows = marshal_sector_windows(_straight_lap(), T0, [(1, 0.0), (2, 250.0)], 500.0)

    # Outline is 500 m but the lap is 1000 m, so sector 2 starts at 500 m (10 s).
    assert windows == [(1, at(0), at(10)), (2, at(10), at(20))]


def test_yellow_only_affects_laps_passing_through_the_sector_while_it_is_shown() -> None:
    windows = [(1, at(0), at(10)), (2, at(10), at(20))]
    yellow_s2_early = [StatusPeriod("yellow", at(0), at(5), 2)]  # car is in sector 1 then
    yellow_s2_late = [StatusPeriod("yellow", at(12), at(30), 2)]

    assert affected_intervals(at(0), at(20), windows, yellow_s2_early) == []
    assert affected_intervals(at(0), at(20), windows, yellow_s2_late) == [
        ("yellow", at(12), at(20))
    ]


def test_track_wide_periods_affect_any_overlapping_lap() -> None:
    sc = [StatusPeriod("sc", at(15), at(100))]

    assert affected_intervals(at(0), at(20), [], sc) == [("sc", at(15), at(20))]
    assert summarise(["yellow", "sc"]) == "sc"
    assert summarise([]) == "green"


@pytest.mark.parametrize(("yellow_sector", "expected_status"), [(2, "yellow"), (12, "green")])
def test_ingestion_flags_laps_and_sections_under_yellow(
    migrated_sqlite_url, tmp_path, yellow_sector, expected_status
) -> None:
    from sqlalchemy import create_engine

    # Lap 2 starts at ~15:05:21.8; marshal sector 2 covers roughly 240-790 m, i.e. the first
    # ~10 s of the lap. Sector 12 is far away at that moment.
    start = "2026-07-04T15:05:20+00:00"
    end = "2026-07-04T15:05:40+00:00"
    rc = [
        {
            "date": start,
            "category": "Flag",
            "flag": "YELLOW",
            "scope": "Sector",
            "sector": yellow_sector,
            "message": "YELLOW",
            "lap_number": 2,
        },
        {
            "date": end,
            "category": "Flag",
            "flag": "CLEAR",
            "scope": "Sector",
            "sector": yellow_sector,
            "message": "CLEAR",
            "lap_number": 2,
        },
    ]
    engine = create_engine(migrated_sqlite_url)
    store = TelemetryStore(tmp_path / "data")
    with Session(engine) as db:
        summary = ingest_session(11322, FakeOpenF1Client(race_control=rc), db, store)
    laps = store.read(summary.telemetry_dir, "laps").set_index("lap_number")
    sections = store.read(summary.telemetry_dir, "section_times", lap_number=2)
    engine.dispose()

    assert laps.loc[2, "track_status"] == expected_status
    assert bool(laps.loc[2, "is_representative"]) == (expected_status == "green")
    flagged = set(sections.loc[sections["track_status"] != "green", "section_name"])
    if expected_status == "yellow":
        assert flagged and flagged <= {"T1", "T2", "T3", "T4"}  # early part of the lap only
    else:
        assert flagged == set()
