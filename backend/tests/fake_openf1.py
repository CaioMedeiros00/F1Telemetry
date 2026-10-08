"""An offline stand-in for OpenF1Client, serving the real-data fixture."""

import gzip
import json
from pathlib import Path
from typing import Any

FIXTURE = Path(__file__).parent / "fixtures" / "silverstone_2026_q_car1.json.gz"


def load_fixture() -> dict[str, Any]:
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as fh:
        return json.load(fh)


class FakeOpenF1Client:
    SESSION_KEY = 11322
    MEETING_KEY = 1289

    def __init__(self, race_control: list[dict[str, Any]] | None = None) -> None:
        self.fixture = load_fixture()
        self.race_control = race_control or []
        self.requests_made = 0

    def get(self, endpoint: str, **params: Any) -> list[dict[str, Any]]:
        self.requests_made += 1
        session = {
            "session_key": self.SESSION_KEY,
            "meeting_key": self.MEETING_KEY,
            "session_name": "Qualifying",
            "session_type": "Qualifying",
            "date_start": "2026-07-04T15:00:00+00:00",
            "date_end": "2026-07-04T16:00:00+00:00",
            "circuit_key": 2,
            "circuit_short_name": "Silverstone",
            "year": 2026,
        }
        data = {
            "sessions": [session],
            "meetings": [
                {
                    "meeting_key": self.MEETING_KEY,
                    "meeting_name": "British Grand Prix",
                    "year": 2026,
                    "country_name": "United Kingdom",
                    "date_start": "2026-07-03T11:30:00+00:00",
                    "circuit_info_url": "fixture://circuit",
                }
            ],
            "drivers": [
                {
                    "driver_number": 1,
                    "name_acronym": "AAA",
                    "full_name": "Test DRIVER",
                    "team_name": "Test Team",
                    "team_colour": "FF8000",
                }
            ],
            "laps": self.fixture["laps"],
            "car_data": self.fixture["car_data"],
            "location": self.fixture["location"],
            "stints": [
                {
                    "driver_number": 1,
                    "stint_number": 2,
                    "lap_start": 2,
                    "lap_end": 3,
                    "compound": "SOFT",
                    "tyre_age_at_start": 3,
                }
            ],
            "pit": [],
            "weather": [],
            "race_control": self.race_control,
        }
        return data[endpoint]

    def get_url(self, url: str, params: dict | None = None) -> Any:
        assert url == "fixture://circuit"
        return self.fixture["circuit"]
