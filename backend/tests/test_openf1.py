import io
import json

import httpx
import pandas as pd
import pytest

from app.ingestion.openf1_client import OpenF1Client, OpenF1Error
from app.ingestion.openf1_source import attach_tyres, car_data_to_canonical, laps_to_canonical
from app.telemetry.loader import load_telemetry_file


def make_client(handler, tmp_path=None, **kwargs) -> tuple[OpenF1Client, list[float]]:
    sleeps: list[float] = []
    client = OpenF1Client(
        "https://api.openf1.org/v1",
        cache_dir=tmp_path,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
        min_interval_s=0,
        **kwargs,
    )
    return client, sleeps


def test_responses_are_cached_on_disk(tmp_path) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json=[{"lap_number": 1}])

    client, _ = make_client(handler, tmp_path)
    first = client.get("laps", session_key=1, driver_number=4)
    second = client.get("laps", driver_number=4, session_key=1)  # same query, other order

    assert first == second == [{"lap_number": 1}]
    assert len(calls) == 1
    assert len(list(tmp_path.rglob("*.json"))) == 1


def test_no_results_404_means_empty_list() -> None:
    client, _ = make_client(lambda r: httpx.Response(404, json={"detail": "No results found."}))

    assert client.get("laps", session_key=1) == []


def test_rate_limited_requests_are_retried_with_backoff() -> None:
    responses = iter([httpx.Response(429), httpx.Response(503), httpx.Response(200, json=[])])
    client, sleeps = make_client(lambda r: next(responses))

    assert client.get("laps") == []
    assert sleeps == [1, 2]


def test_retry_after_header_is_respected() -> None:
    responses = iter(
        [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json=[])]
    )
    client, sleeps = make_client(lambda r: next(responses))

    client.get("laps")

    assert sleeps == [7.0]


def test_client_errors_are_not_retried() -> None:
    client, sleeps = make_client(lambda r: httpx.Response(400))

    with pytest.raises(OpenF1Error):
        client.get("laps")
    assert sleeps == []


def test_gives_up_after_max_retries() -> None:
    client, sleeps = make_client(lambda r: httpx.Response(500), max_retries=2)

    with pytest.raises(OpenF1Error):
        client.get("laps")
    assert len(sleeps) == 2


def test_car_data_mapping() -> None:
    rows = [
        {
            "date": "2026-07-04T15:00:00.1+00:00",
            "driver_number": 1,
            "speed": 300,
            "throttle": 100,
            "brake": 0,
            "n_gear": 8,
            "rpm": 11000,
            "drs": None,
        },
        {
            "date": "2026-07-04T15:00:00.3+00:00",
            "driver_number": 1,
            "speed": 0,
            "throttle": 104,
            "brake": 104,
            "n_gear": 0,
            "rpm": 0,
            "drs": None,
        },
        {
            "date": "2026-07-04T15:00:00.5+00:00",
            "driver_number": 1,
            "speed": 150,
            "throttle": 0,
            "brake": 100,
            "n_gear": 3,
            "rpm": 9000,
            "drs": None,
        },
    ]

    car = car_data_to_canonical(rows)

    assert car["speed_kmh"].tolist() == [300, 0, 150]
    assert pd.isna(car["throttle_pct"].iloc[1]) and pd.isna(car["brake"].iloc[1])
    assert car["brake"].iloc[2] == 1.0
    assert "drs" not in car.columns


def test_tyre_age_is_counted_from_stint_start() -> None:
    laps = laps_to_canonical(
        [
            {
                "driver_number": 1,
                "lap_number": n,
                "date_start": "2026-07-04T15:00:00+00:00",
                "lap_duration": 90.0,
                "is_pit_out_lap": n == 5,
            }
            for n in range(1, 8)
        ]
    )
    stints = pd.DataFrame(
        {
            "driver_number": [1, 1],
            "stint": [1, 2],
            "lap_start": [1, 5],
            "lap_end": [4, 7],
            "compound": ["MEDIUM", "HARD"],
            "tyre_age_at_start": [0, 2],
        }
    )

    out = attach_tyres(laps, stints)

    assert out["compound"].tolist() == ["MEDIUM"] * 4 + ["HARD"] * 3
    assert out["tyre_age_laps"].tolist() == [0, 1, 2, 3, 2, 3, 4]


def test_csv_loader_maps_common_column_names() -> None:
    csv = (
        "Timestamp,Driver,Speed,Throttle,Brake,nGear,RPM,Lap,Extra\n"
        "2026-07-04T15:00:00Z,44,300,100,0,8,11000,3,x\n"
    )

    df = load_telemetry_file(io.BytesIO(csv.encode()), file_format="csv")

    assert list(df.columns) == [
        "date",
        "driver_number",
        "speed_kmh",
        "throttle_pct",
        "brake",
        "gear",
        "rpm",
        "lap_number",
        "extra",
    ]


def test_unsupported_file_format_is_rejected() -> None:
    with pytest.raises(ValueError):
        load_telemetry_file(io.BytesIO(json.dumps({}).encode()), file_format="json")
