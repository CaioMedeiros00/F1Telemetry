"""Summarise the processed dataset: laps, validity, track status and corner records per session.

uv run python scripts/season_summary.py [--season 2026] [--markdown]
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.config import get_settings  # noqa: E402
from app.database import repositories as repo  # noqa: E402
from app.database.connection import build_engine, build_session_factory  # noqa: E402
from app.storage.telemetry_store import TelemetryStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--markdown", action="store_true", help="print a Markdown table")
    args = parser.parse_args()

    settings = get_settings()
    store = TelemetryStore(settings.data_dir)
    rows = []
    with build_session_factory(build_engine(settings.database_url))() as db:
        for s in repo.list_sessions(db):
            session = repo.get_session(db, s["session_key"])
            if s["season"] != args.season or session.telemetry_dir is None:
                continue
            laps = store.read(session.telemetry_dir, "laps")
            try:
                features = store.read(session.telemetry_dir, "section_features")
            except FileNotFoundError:
                features = pd.DataFrame()
            usable = (
                features[features["is_representative"] & (features["track_status"] == "green")]
                if not features.empty
                else features
            )
            rows.append(
                {
                    "event": s["meeting_name"].replace(" Grand Prix", " GP"),
                    "session": s["session_name"],
                    "laps": len(laps),
                    "valid": int(laps["is_valid"].sum()),
                    "representative": int(laps["is_representative"].sum()),
                    "corner_records": len(features),
                    "ml_ready_records": len(usable),
                }
            )
    table = pd.DataFrame(rows)
    totals = table.select_dtypes("number").sum()
    table.loc[len(table)] = {"event": "Total", "session": f"{len(rows)} sessions", **totals}
    print(_markdown(table) if args.markdown else table.to_string(index=False))
    return 0


def _markdown(table: pd.DataFrame) -> str:
    header = "| " + " | ".join(table.columns) + " |"
    align = (
        "|"
        + "|".join(
            "---:" if pd.api.types.is_numeric_dtype(table[c]) else "---" for c in table.columns
        )
        + "|"
    )
    body = [
        "| " + " | ".join(f"{v:,}" if isinstance(v, int | float) else str(v) for v in row) + " |"
        for row in table.itertuples(index=False)
    ]
    return "\n".join([header, align, *body])


if __name__ == "__main__":
    raise SystemExit(main())
