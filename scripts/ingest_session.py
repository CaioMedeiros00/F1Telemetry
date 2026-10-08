"""Ingest OpenF1 sessions into the platform.

Examples:
    uv run python scripts/ingest_session.py --list 2026
    uv run python scripts/ingest_session.py --session-key 11322
    uv run python scripts/ingest_session.py --season 2026 --meeting British --session Qualifying
    uv run python scripts/ingest_session.py --season 2026 --session Qualifying --all-meetings
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.config import get_settings  # noqa: E402
from app.database.connection import build_engine, build_session_factory  # noqa: E402
from app.ingestion.openf1_client import OpenF1Client  # noqa: E402
from app.services.ingestion_service import IngestionSummary, ingest_session  # noqa: E402
from app.storage.telemetry_store import TelemetryStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--list", type=int, metavar="SEASON", help="list available sessions")
    parser.add_argument("--session-key", type=int, action="append", default=[])
    parser.add_argument("--season", type=int)
    parser.add_argument("--meeting", help="substring of the meeting name, e.g. 'British'")
    parser.add_argument("--session", help="session name, e.g. 'Qualifying' or 'Race'")
    parser.add_argument(
        "--all-meetings", action="store_true", help="every past meeting of the season"
    )
    parser.add_argument("--drivers", type=int, nargs="*", help="limit to these car numbers")
    parser.add_argument(
        "--redefine-sections",
        action="store_true",
        help="derive track sections again from this session instead of reusing stored ones",
    )
    args = parser.parse_args()

    settings = get_settings()
    client = OpenF1Client(
        settings.openf1_base_url, cache_dir=settings.data_dir / "cache" / "openf1"
    )

    if args.list:
        for s in _past_sessions(client, args.list):
            print(
                f"{s['session_key']:>6}  {s['date_start'][:10]}  "
                f"{s['circuit_short_name']:<20} {s['session_name']}"
            )
        return 0

    keys = list(args.session_key)
    if args.season and args.session:
        matches = [
            s
            for s in _past_sessions(client, args.season)
            if s["session_name"].lower() == args.session.lower()
            and (
                args.all_meetings
                or (args.meeting or "").lower() in _meeting_name(client, s).lower()
            )
        ]
        if not args.all_meetings and not args.meeting:
            parser.error("--meeting or --all-meetings is required with --season/--session")
        keys += [s["session_key"] for s in matches]
    if not keys:
        parser.error("no sessions selected")

    session_factory = build_session_factory(build_engine(settings.database_url))
    store = TelemetryStore(settings.data_dir)
    failures = 0
    for key in keys:
        with session_factory() as db:
            try:
                _print_summary(
                    ingest_session(key, client, db, store, args.drivers, args.redefine_sections)
                )
            except Exception as exc:  # report and continue with the next session
                failures += 1
                print(f"[{key}] FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
    print(f"\nOpenF1 requests made: {client.requests_made} (others served from cache)")
    return 1 if failures else 0


def _past_sessions(client: OpenF1Client, season: int) -> list[dict]:
    sessions = client.get("sessions", year=season)
    meetings = {m["meeting_key"]: m for m in client.get("meetings", year=season)}
    now = datetime.now(UTC).isoformat()
    return [
        s
        for s in sessions
        if (s.get("date_end") or "") < now
        and not s.get("is_cancelled")
        and not meetings.get(s["meeting_key"], {}).get("is_cancelled")
    ]


def _meeting_name(client: OpenF1Client, session: dict) -> str:
    meetings = client.get("meetings", meeting_key=session["meeting_key"])
    return meetings[0]["meeting_name"] if meetings else ""


def _print_summary(s: IngestionSummary) -> None:
    print(f"\n[{s.session_key}] {s.meeting_name} - {s.session_name}")
    print(
        f"  drivers {s.n_drivers}, laps {s.n_laps} ({s.n_valid_laps} valid), "
        f"samples {s.n_samples:,}"
    )
    print(
        f"  representative laps {s.n_representative_laps}, "
        f"corner records {s.n_section_features:,}, track status {s.track_status}"
    )
    print(f"  reference lap {s.reference_lap}, lap distance {s.reference_distance_m:.1f} m")
    reused = " (reused)" if s.sections_reused else " (new)"
    print(f"  sections{reused}: {', '.join(s.sections)}")
    print(f"  invalid laps: {s.invalid_reasons}")
    print(f"  cleaning: {s.cleaning_log}")
    for issue in s.lap_issues:
        print(f"  lap-data {issue.severity}: {issue.message}")
    print(f"  telemetry: data/{s.telemetry_dir}")


if __name__ == "__main__":
    raise SystemExit(main())
