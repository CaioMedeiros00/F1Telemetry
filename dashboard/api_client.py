"""Thin HTTP client for the FastAPI backend. The dashboard gets all data through here."""

import os
from functools import lru_cache
from typing import Any

import httpx

API_URL = os.environ.get("F1PERF_API_URL", "http://127.0.0.1:8000")
_http = httpx.Client(base_url=API_URL, timeout=30.0)


class ApiError(RuntimeError):
    pass


def _get(path: str, **params: Any) -> Any:
    try:
        response = _http.get(path, params=params or None)
    except httpx.HTTPError as exc:
        raise ApiError(f"Backend not reachable at {API_URL} ({exc.__class__.__name__})") from exc
    if response.status_code >= 400:
        detail = response.json().get("detail", response.text) if response.content else ""
        raise ApiError(f"{response.status_code}: {detail}")
    return response.json()


def sessions() -> list[dict]:
    # Not cached: newly ingested sessions should appear on reload.
    return _get("/sessions")


# Processed session data does not change while the dashboard runs, so it is cached.
@lru_cache(maxsize=64)
def drivers(session_key: int) -> list[dict]:
    return _get(f"/sessions/{session_key}/drivers")


@lru_cache(maxsize=64)
def laps(session_key: int) -> list[dict]:
    return _get(f"/sessions/{session_key}/laps")


@lru_cache(maxsize=32)
def track(session_key: int) -> dict:
    return _get(f"/sessions/{session_key}/track")


@lru_cache(maxsize=256)
def telemetry(session_key: int, driver_number: int, lap_number: int) -> dict:
    return _get(f"/sessions/{session_key}/laps/{driver_number}/{lap_number}/telemetry")


@lru_cache(maxsize=32)
def theoretical(session_key: int) -> dict:
    return _get(f"/sessions/{session_key}/theoretical-best")


@lru_cache(maxsize=256)
def compare(session_key: int, driver_a: int, lap_a: int, driver_b: int, lap_b: int) -> dict:
    return _get(
        f"/sessions/{session_key}/compare",
        driver_a=driver_a,
        lap_a=lap_a,
        driver_b=driver_b,
        lap_b=lap_b,
    )
