"""Start the API (port 8000) and the dashboard (port 8050) together.

    uv run python scripts/run_dashboard.py      then open http://127.0.0.1:8050

Requires PostgreSQL to be running (docker compose up -d db). Stop with Ctrl+C.
"""

import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    api = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--app-dir",
            "backend",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
        ],
        cwd=ROOT,
    )
    try:
        for _ in range(60):
            try:
                health = httpx.get("http://127.0.0.1:8000/health", timeout=5).json()
                break
            except httpx.HTTPError:
                time.sleep(0.5)
        else:
            print("API did not start", file=sys.stderr)
            return 1
        if health["database"] != "ok":
            print("Warning: database unavailable - run `docker compose up -d db`", file=sys.stderr)

        dashboard = subprocess.Popen([sys.executable, "app.py"], cwd=ROOT / "dashboard")
        print("\n  Dashboard: http://127.0.0.1:8050    API docs: http://127.0.0.1:8000/docs\n")
        dashboard.wait()
    except KeyboardInterrupt:
        pass
    finally:
        api.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
