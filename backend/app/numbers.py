"""Conversions shared by the analysis and API layers."""

import math
from typing import Any


def optional_float(value: Any) -> float | None:
    """``value`` as a float, or None when it is missing (None, NaN, NaT, pandas NA)."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number
