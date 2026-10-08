"""Read endpoints used by the dashboard, on the ingested real-data fixture."""

import pytest
from fastapi.testclient import TestClient

KEY = 11322


def test_drivers_are_ranked_by_best_valid_lap(api: TestClient) -> None:
    drivers = api.get(f"/sessions/{KEY}/drivers").json()

    assert drivers == [
        {
            "position": 1,
            "driver_number": 1,
            "driver": "AAA",
            "full_name": "Test DRIVER",
            "team_name": "Test Team",
            "team_colour": "FF8000",
            "n_laps": 3,
            "n_valid_laps": 1,
            "best_lap_s": pytest.approx(90.186),
            "best_lap_number": 2,
            "gap_to_fastest_s": 0.0,
        }
    ]


def test_track_layout_has_outline_corners_and_sections(api: TestClient) -> None:
    track = api.get(f"/sessions/{KEY}/track").json()

    assert track["circuit"] == "Silverstone"
    assert len(track["outline_x"]) == len(track["outline_y"]) > 500
    assert [c["number"] for c in track["corners"]] == list(range(1, 19))
    assert track["sections"][0]["name"] == "T1" and track["sections"][0]["start_ref_m"] == 0


def test_lap_telemetry_is_columnar_and_aligned(api: TestClient) -> None:
    tel = api.get(f"/sessions/{KEY}/laps/1/2/telemetry").json()

    assert tel["driver"] == "AAA" and tel["lap_time_s"] == pytest.approx(90.186)
    n = len(tel["distance_m"])
    assert n > 300
    assert all(len(tel[c]) == n for c in ("speed_kmh", "throttle_pct", "x", "section_index"))
    assert tel["distance_m"] == sorted(tel["distance_m"])


def test_comparing_a_lap_with_itself_gives_zero_deltas(api: TestClient) -> None:
    cmp = api.get(
        f"/sessions/{KEY}/compare", params={"driver_a": 1, "lap_a": 2, "driver_b": 1, "lap_b": 2}
    ).json()

    assert cmp["lap_time_delta_s"] == 0
    assert cmp["timing_uncertainty_s"] == 0.05
    assert all(s["delta_s"] == 0 and s["within_uncertainty"] for s in cmp["sections"])
    assert all(s["faster"] is None for s in cmp["sections"])


def test_invalid_laps_have_no_section_comparison(api: TestClient) -> None:
    response = api.get(
        f"/sessions/{KEY}/compare", params={"driver_a": 1, "lap_a": 2, "driver_b": 1, "lap_b": 3}
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "path",
    ["/sessions/999/drivers", "/sessions/999/track", f"/sessions/{KEY}/laps/1/99/telemetry"],
)
def test_unknown_resources_are_404(api: TestClient, path: str) -> None:
    assert api.get(path).status_code == 404


def test_lap_analysis_has_lap_and_corner_metrics(api: TestClient) -> None:
    result = api.get(f"/sessions/{KEY}/laps/1/2/analysis").json()

    assert result["is_representative"] and result["track_status"] == "green"
    assert result["metrics"]["max_speed_kmh"] > 290
    assert result["metrics"]["braking_zones"] >= 6
    corners = result["corners"]
    assert len(corners) >= 10
    dips = [c for c in corners if c["has_speed_minimum"]]
    assert len(dips) >= 8
    assert all(c["apex_speed_kmh"] < c["approach_speed_kmh"] for c in dips)
    assert all(c["apex_speed_kmh"] <= c["approach_speed_kmh"] for c in corners)
    assert {c["corner_type"] for c in corners} <= {"braking", "lift", "flat"}


def test_comparison_includes_sectors_trace_and_corners(api: TestClient) -> None:
    cmp = api.get(
        f"/sessions/{KEY}/compare", params={"driver_a": 1, "lap_a": 2, "driver_b": 1, "lap_b": 2}
    ).json()

    assert [s["name"] for s in cmp["sectors"]] == ["S1", "S2", "S3"]
    assert all(s["delta_s"] == 0 for s in cmp["sectors"])
    trace = cmp["trace"]
    assert len(trace["distance_ref_m"]) == len(trace["delta_s"]) > 1000
    assert max(abs(v) for v in trace["delta_s"]) == 0
    assert cmp["corners_a"] == cmp["corners_b"] and len(cmp["corners_a"]) >= 10


def test_telemetry_includes_aligned_distance(api: TestClient) -> None:
    tel = api.get(f"/sessions/{KEY}/laps/1/2/telemetry").json()

    assert len(tel["distance_ref_m"]) == len(tel["distance_m"])
    assert tel["distance_ref_m"][0] == 0
    assert tel["distance_ref_m"] == sorted(tel["distance_ref_m"])


def test_theoretical_best_endpoint(api: TestClient) -> None:
    result = api.get(f"/sessions/{KEY}/theoretical-best").json()

    driver = result["drivers"][0]
    assert driver["best_lap_number"] == 2
    # One valid lap only: the theoretical best from sectors equals the actual lap.
    assert driver["potential_sectors_s"] == pytest.approx(0, abs=1e-9)
    assert result["ideal_sectors_s"] == pytest.approx(driver["best_lap_s"])
    assert [s["name"] for s in result["ideal_sectors"]] == ["S1", "S2", "S3"]
