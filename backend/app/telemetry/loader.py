"""Loading telemetry files (CSV or Parquet) into the canonical schema."""

from pathlib import Path
from typing import IO

import pandas as pd

# Common alternative column names → canonical names. Matching is case-insensitive.
COLUMN_ALIASES: dict[str, str] = {
    "timestamp": "date",
    "driver": "driver_number",
    "car_number": "driver_number",
    "speed": "speed_kmh",
    "throttle": "throttle_pct",
    "n_gear": "gear",
    "ngear": "gear",
    "lap": "lap_number",
    "lapnumber": "lap_number",
    "distance": "distance_m",
}


def normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Rename known aliases to canonical names; unknown columns are kept unchanged."""
    renamed = {}
    for col in df.columns:
        key = str(col).strip().lower()
        renamed[col] = COLUMN_ALIASES.get(key, key)
    return df.rename(columns=renamed)


def load_telemetry_file(
    source: str | Path | IO[bytes], file_format: str | None = None
) -> pd.DataFrame:
    """Read a CSV or Parquet telemetry file and normalise its column names.

    Values are *not* validated here; pass the result to ``validate_telemetry``.
    """
    if file_format is None:
        file_format = Path(str(getattr(source, "name", source))).suffix.lstrip(".").lower()
    if file_format == "parquet":
        df = pd.read_parquet(source)
    elif file_format in ("csv", "txt", ""):
        df = pd.read_csv(source)
    else:
        raise ValueError(f"Unsupported telemetry file format: {file_format!r}")
    return normalise_columns(df)
