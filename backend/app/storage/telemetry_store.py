"""Parquet storage for processed telemetry (the file half of the hybrid storage).

Layout (relative to the data directory)::

    processed/<season>/<session_key>/samples.parquet        one row per telemetry sample
    processed/<season>/<session_key>/laps.parquet           one row per lap
    processed/<season>/<session_key>/section_times.parquet  one row per lap x section
    processed/<season>/<session_key>/section_features.parquet  corner metrics per lap x section
"""

from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

TABLES = ("samples", "laps", "section_times", "section_features")


class TelemetryStore:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)

    def session_dir(self, season: int, session_key: int) -> Path:
        """Path relative to the data directory (stored in the database)."""
        return Path("processed") / str(season) / str(session_key)

    def write(self, season: int, session_key: int, frames: dict[str, pd.DataFrame]) -> Path:
        unknown = set(frames) - set(TABLES)
        if unknown:
            raise ValueError(f"Unknown telemetry tables: {sorted(unknown)}")
        relative = self.session_dir(season, session_key)
        target = self.data_dir / relative
        target.mkdir(parents=True, exist_ok=True)
        for name, frame in frames.items():
            frame.to_parquet(target / f"{name}.parquet", index=False)
        return relative

    def read(
        self,
        relative_dir: str | Path,
        table: str,
        driver_number: int | None = None,
        lap_number: int | None = None,
    ) -> pd.DataFrame:
        if table not in TABLES:
            raise ValueError(f"Unknown telemetry table {table!r}")
        path = self.data_dir / relative_dir / f"{table}.parquet"
        filters = []
        if driver_number is not None:
            filters.append(("driver_number", "==", driver_number))
        if lap_number is not None:
            filters.append(("lap_number", "==", lap_number))
        return pq.read_table(path, filters=filters or None).to_pandas()
