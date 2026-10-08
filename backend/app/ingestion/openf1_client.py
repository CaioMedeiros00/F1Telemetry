"""HTTP client for the OpenF1 API (and the MultiViewer circuit endpoint it links to).

* Every successful response is cached on disk, so a session is downloaded only once and every
  experiment can be re-run offline on exactly the same raw data (reproducibility).
* Requests are spaced by ``min_interval_s`` because OpenF1 does not document its rate limits.
* HTTP 429 / 5xx responses and network errors are retried with exponential back-off.
"""

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx


class OpenF1Error(RuntimeError):
    pass


class OpenF1Client:
    def __init__(
        self,
        base_url: str = "https://api.openf1.org/v1",
        cache_dir: Path | None = None,
        min_interval_s: float = 0.4,
        max_retries: int = 5,
        timeout_s: float = 120.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.base_url = base_url.rstrip("/")
        self.cache_dir = cache_dir
        self.min_interval_s = min_interval_s
        self.max_retries = max_retries
        self._sleep = sleep
        self._last_request = 0.0
        self._http = httpx.Client(timeout=timeout_s, transport=transport)
        self.requests_made = 0

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "OpenF1Client":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def get(self, endpoint: str, **params: Any) -> list[dict[str, Any]]:
        """Query an OpenF1 endpoint; an empty result is returned as ``[]``."""
        query = {k: v for k, v in params.items() if v is not None}
        data = self.get_url(f"{self.base_url}/{endpoint}", query, empty_on_404=True)
        if not isinstance(data, list):
            raise OpenF1Error(f"Unexpected response type from {endpoint}: {type(data).__name__}")
        return data

    def get_url(
        self, url: str, params: dict[str, Any] | None = None, empty_on_404: bool = False
    ) -> Any:
        params = params or {}
        cache_file = self._cache_file(url, params)
        if cache_file is not None and cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))

        data = self._fetch(url, params, empty_on_404)
        if cache_file is not None:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            tmp.replace(cache_file)
        return data

    def _fetch(self, url: str, params: dict[str, Any], empty_on_404: bool) -> Any:
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                response = self._http.get(url, params=params)
            except httpx.TransportError as exc:
                if attempt == self.max_retries:
                    raise OpenF1Error(f"Network error for {url}: {exc}") from exc
                self._sleep(2**attempt)
                continue

            if response.status_code == 404 and empty_on_404:
                return []
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == self.max_retries:
                    break
                retry_after = response.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt
                self._sleep(delay)
                continue
            if response.status_code >= 400:
                raise OpenF1Error(f"HTTP {response.status_code} for {response.url}")
            return response.json()
        raise OpenF1Error(f"Giving up on {url} after {self.max_retries} retries")

    def _throttle(self) -> None:
        wait = self._last_request + self.min_interval_s - time.monotonic()
        if wait > 0:
            self._sleep(wait)
        self._last_request = time.monotonic()
        self.requests_made += 1

    def _cache_file(self, url: str, params: dict[str, Any]) -> Path | None:
        if self.cache_dir is None:
            return None
        key = url + "?" + urlencode(sorted((k, str(v)) for k, v in params.items()))
        digest = hashlib.sha256(key.encode()).hexdigest()[:24]
        endpoint = url.rstrip("/").split("/")[-1] if "openf1" in url else "external"
        return self.cache_dir / _safe(endpoint) / f"{digest}.json"


def _safe(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name) or "root"
