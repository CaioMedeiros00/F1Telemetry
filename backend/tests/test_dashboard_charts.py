"""Dashboard figure builders, fed with real API payloads from the ingested fixture."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))

import charts  # noqa: E402
import theme  # noqa: E402

KEY = 11322


@pytest.fixture
def payloads(api: TestClient) -> dict:
    get = lambda path, **params: api.get(path, params=params).json()  # noqa: E731
    return {
        "drivers": get(f"/sessions/{KEY}/drivers"),
        "laps": get(f"/sessions/{KEY}/laps"),
        "track": get(f"/sessions/{KEY}/track"),
        "tel": get(f"/sessions/{KEY}/laps/1/2/telemetry"),
        "cmp": get(f"/sessions/{KEY}/compare", driver_a=1, lap_a=2, driver_b=1, lap_b=2),
    }


def test_gap_chart_labels_the_fastest_driver(payloads) -> None:
    fig = charts.gap_to_fastest(payloads["drivers"])

    assert fig.data[0].text == ("Fastest",)


def test_telemetry_chart_has_four_panels_per_lap(payloads) -> None:
    tel = payloads["tel"]
    fig = charts.telemetry_traces(tel, tel, "A", "B", payloads["track"]["sections"])

    assert len(fig.data) == 8
    assert [t.line.color for t in fig.data[:4]] == [theme.LAP_A] * 4


@pytest.mark.parametrize("mode", ["sections", "speed"])
def test_track_map_renders_in_both_modes(payloads, mode) -> None:
    fig = charts.track_map(payloads["track"], payloads["tel"], payloads["cmp"], mode, "A", "B")

    assert len(fig.data) >= 3  # outline, lap, start/finish marker
    assert fig.layout.yaxis.scaleanchor == "x"


def test_identical_laps_show_only_neutral_sections(payloads) -> None:
    fig = charts.section_deltas(payloads["cmp"], "A", "B")

    assert set(fig.data[0].marker.color) == {theme.NEUTRAL}


def test_invalid_reasons_are_counted_with_readable_labels(payloads) -> None:
    fig = charts.invalid_reasons(payloads["laps"])

    assert dict(zip(fig.data[0].y, fig.data[0].x, strict=True)) == {
        "Pit-in lap": 1,
        "Pit-out lap": 1,
    }


def test_lap_time_formatting() -> None:
    assert theme.format_lap_time(88.111) == "1:28.111"
    assert theme.format_delta(-0.2041) == "-0.204s"
    assert theme.format_lap_time(None) == "—"
