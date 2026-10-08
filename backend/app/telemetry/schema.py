"""Canonical telemetry data model.

Every data source (OpenF1, CSV files, ...) is converted to these column names and units before
entering the processing pipeline, so the pipeline never depends on a particular source.

Two stages exist:

* **raw samples**: time-stamped car telemetry for one or more drivers (``RAW_REQUIRED``);
* **lap samples**: the same samples after lap segmentation, which adds ``lap_number``,
  ``time_s`` (seconds since the lap started) and ``distance_m`` (``LAP_REQUIRED``).
"""

from dataclasses import dataclass
from typing import Literal

# Location coordinates from the F1 live-timing feed (and MultiViewer circuit outlines) are in
# decimetres. Verified empirically: the Silverstone outline measures 58,346 units vs 5,891 m.
POSITION_UNITS_PER_METRE = 10.0


@dataclass(frozen=True)
class ChannelSpec:
    name: str
    kind: Literal["datetime", "int", "float"]
    unit: str
    minimum: float | None = None
    maximum: float | None = None
    # How the channel is filled between samples: continuous signals are interpolated
    # linearly, discrete ones (gear, on/off brake) hold their previous value.
    interpolation: Literal["linear", "previous", "none"] = "linear"
    description: str = ""


CHANNELS: dict[str, ChannelSpec] = {
    spec.name: spec
    for spec in (
        ChannelSpec("date", "datetime", "UTC", interpolation="none", description="Sample time"),
        ChannelSpec("driver_number", "int", "-", 1, 99, "none", "Car number"),
        ChannelSpec("speed_kmh", "float", "km/h", 0, 400, "linear", "Car speed"),
        ChannelSpec("throttle_pct", "float", "%", 0, 100, "linear", "Throttle position"),
        ChannelSpec("brake", "float", "0-1", 0, 1, "previous", "Brake (binary in OpenF1)"),
        ChannelSpec("gear", "int", "-", 0, 8, "previous", "Gear (0 = neutral)"),
        ChannelSpec("rpm", "float", "rpm", 0, 20_000, "linear", "Engine speed"),
        ChannelSpec("drs", "int", "-", 0, 14, "previous", "DRS status (absent from 2026)"),
        ChannelSpec("x", "float", "dm", interpolation="linear", description="Position X"),
        ChannelSpec("y", "float", "dm", interpolation="linear", description="Position Y"),
        ChannelSpec("z", "float", "dm", interpolation="linear", description="Position Z"),
        ChannelSpec("lap_number", "int", "-", 1, 500, "none", "Lap number (from 1)"),
        ChannelSpec("time_s", "float", "s", 0, None, "linear", "Time since lap start"),
        ChannelSpec("distance_m", "float", "m", 0, None, "linear", "Distance since lap start"),
    )
}

RAW_REQUIRED: tuple[str, ...] = (
    "date",
    "driver_number",
    "speed_kmh",
    "throttle_pct",
    "brake",
    "gear",
    "rpm",
)
POSITION_COLUMNS: tuple[str, ...] = ("x", "y", "z")
LAP_REQUIRED: tuple[str, ...] = (*RAW_REQUIRED, "lap_number", "time_s", "distance_m")

LINEAR_CHANNELS: tuple[str, ...] = tuple(
    name for name, spec in CHANNELS.items() if spec.interpolation == "linear"
)
STEP_CHANNELS: tuple[str, ...] = tuple(
    name for name, spec in CHANNELS.items() if spec.interpolation == "previous"
)
