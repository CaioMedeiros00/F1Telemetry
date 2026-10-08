"""Build the small real-data test fixture from the OpenF1 cache.

Extracts car #1's push lap 2 and in-lap 3 (plus pit-out lap 4's metadata) from Silverstone
2026 qualifying (session 11322) into backend/tests/fixtures/silverstone_2026_q_car1.json.gz.

    uv run python scripts/make_test_fixture.py
"""

import gzip
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import get_settings  # noqa: E402
from app.ingestion.openf1_client import OpenF1Client  # noqa: E402

SESSION_KEY, DRIVER, LAPS = 11322, 1, (2, 3, 4)
MARGIN_S = 5.0


def main() -> None:
    settings = get_settings()
    client = OpenF1Client(
        settings.openf1_base_url, cache_dir=settings.data_dir / "cache" / "openf1"
    )
    laps = [
        lap
        for lap in client.get("laps", session_key=SESSION_KEY, driver_number=DRIVER)
        if lap["lap_number"] in LAPS
    ]
    start = pd.Timestamp(laps[0]["date_start"]) - pd.Timedelta(seconds=MARGIN_S)
    end = pd.Timestamp(laps[1]["date_start"]) + pd.Timedelta(
        seconds=laps[1]["lap_duration"] + MARGIN_S
    )

    def window(rows: list[dict]) -> list[dict]:
        return [r for r in rows if start <= pd.Timestamp(r["date"]) <= end]

    session = client.get("sessions", session_key=SESSION_KEY)[0]
    meeting = client.get("meetings", meeting_key=session["meeting_key"])[0]
    fixture = {
        "source": f"OpenF1 session {SESSION_KEY}, car {DRIVER}, laps {LAPS}",
        "laps": laps,
        "car_data": window(client.get("car_data", session_key=SESSION_KEY, driver_number=DRIVER)),
        "location": window(client.get("location", session_key=SESSION_KEY, driver_number=DRIVER)),
        "circuit": client.get_url(meeting["circuit_info_url"]),
    }
    target = ROOT / "backend" / "tests" / "fixtures" / "silverstone_2026_q_car1.json.gz"
    target.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(target, "wt", encoding="utf-8") as fh:
        json.dump(fixture, fh)
    print(
        f"wrote {target} ({target.stat().st_size / 1024:.0f} KiB): "
        f"{len(fixture['car_data'])} car rows, {len(fixture['location'])} location rows"
    )


if __name__ == "__main__":
    main()
