"""OpenF1 → canonical data model.

This is the only module that knows OpenF1's field names, units and quirks. Everything
downstream works on the canonical schema defined in ``app.telemetry.schema``.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.ingestion.openf1_client import OpenF1Client
from app.telemetry.track import Circuit, Corner

# OpenF1 marks unavailable throttle/brake readings (mostly in the garage) with 104.
OPENF1_SENTINEL = 104


@dataclass
class RawSession:
    meeting: dict[str, Any]
    session: dict[str, Any]
    drivers: pd.DataFrame
    laps: pd.DataFrame
    stints: pd.DataFrame
    pits: pd.DataFrame
    weather: pd.DataFrame
    car_data: pd.DataFrame
    location: pd.DataFrame
    circuit: Circuit
    race_control: pd.DataFrame


def fetch_session(
    client: OpenF1Client, session_key: int, driver_numbers: list[int] | None = None
) -> RawSession:
    sessions = client.get("sessions", session_key=session_key)
    if not sessions:
        raise LookupError(f"OpenF1 session {session_key} not found")
    session = sessions[0]
    meetings = client.get("meetings", meeting_key=session["meeting_key"])
    meeting = meetings[0] if meetings else {}

    drivers = drivers_to_canonical(client.get("drivers", session_key=session_key))
    numbers = driver_numbers or sorted(drivers["driver_number"].unique().tolist())
    drivers = drivers[drivers["driver_number"].isin(numbers)]

    car_parts, loc_parts, lap_parts = [], [], []
    for number in numbers:
        car_parts.append(client.get("car_data", session_key=session_key, driver_number=number))
        loc_parts.append(client.get("location", session_key=session_key, driver_number=number))
        lap_parts.append(client.get("laps", session_key=session_key, driver_number=number))

    circuit_info = client.get_url(meeting["circuit_info_url"]) if meeting else None
    circuit = circuit_from_multiviewer(
        circuit_info, session["circuit_key"], session["year"], session["circuit_short_name"]
    )
    return RawSession(
        meeting=meeting,
        session=session,
        drivers=drivers.reset_index(drop=True),
        laps=laps_to_canonical(_flatten(lap_parts)),
        stints=stints_to_canonical(client.get("stints", session_key=session_key), numbers),
        pits=pd.DataFrame(client.get("pit", session_key=session_key)),
        weather=pd.DataFrame(client.get("weather", session_key=session_key)),
        car_data=car_data_to_canonical(_flatten(car_parts)),
        location=location_to_canonical(_flatten(loc_parts)),
        circuit=circuit,
        race_control=race_control_to_canonical(client.get("race_control", session_key=session_key)),
    )


def race_control_to_canonical(rows: list[dict[str, Any]]) -> pd.DataFrame:
    columns = ["date", "category", "flag", "scope", "sector", "message", "lap_number"]
    if not rows:
        return pd.DataFrame(columns=columns)
    raw = pd.DataFrame(rows).reindex(columns=columns)
    raw["date"] = _dates(raw["date"])
    raw["message"] = raw["message"].fillna("").astype(str)
    return raw.sort_values("date").reset_index(drop=True)


def _flatten(parts: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    return [row for part in parts for row in part]


def _dates(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values, utc=True, format="ISO8601")


def car_data_to_canonical(rows: list[dict[str, Any]]) -> pd.DataFrame:
    columns = ["date", "driver_number", "speed_kmh", "throttle_pct", "brake", "gear", "rpm", "drs"]
    if not rows:
        return pd.DataFrame(columns=columns)
    raw = pd.DataFrame(rows)
    throttle = raw["throttle"].astype(float)
    brake = raw["brake"].astype(float)
    out = pd.DataFrame(
        {
            "date": _dates(raw["date"]),
            "driver_number": raw["driver_number"].astype(int),
            "speed_kmh": raw["speed"].astype(float),
            "throttle_pct": throttle.where(throttle != OPENF1_SENTINEL),
            # OpenF1 brake is 0 (off) or 100 (on); canonical brake is 0-1.
            "brake": (brake.where(brake != OPENF1_SENTINEL) / 100.0),
            "gear": raw["n_gear"].astype(float),
            "rpm": raw["rpm"].astype(float),
            "drs": pd.to_numeric(raw.get("drs"), errors="coerce"),
        }
    )
    # DRS was abolished for 2026 and the field is always null; drop it rather than carry an
    # empty channel through the pipeline.
    return out.drop(columns="drs") if out["drs"].isna().all() else out


def location_to_canonical(rows: list[dict[str, Any]]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["date", "driver_number", "x", "y", "z"])
    raw = pd.DataFrame(rows)
    return pd.DataFrame(
        {
            "date": _dates(raw["date"]),
            "driver_number": raw["driver_number"].astype(int),
            "x": raw["x"].astype(float),
            "y": raw["y"].astype(float),
            "z": raw["z"].astype(float),
        }
    )


def laps_to_canonical(rows: list[dict[str, Any]]) -> pd.DataFrame:
    mapping = {
        "driver_number": "driver_number",
        "lap_number": "lap_number",
        "date_start": "date_start",
        "lap_duration": "lap_duration_s",
        "duration_sector_1": "sector1_s",
        "duration_sector_2": "sector2_s",
        "duration_sector_3": "sector3_s",
        "i1_speed": "i1_speed_kmh",
        "i2_speed": "i2_speed_kmh",
        "st_speed": "speed_trap_kmh",
        "is_pit_out_lap": "is_pit_out_lap",
    }
    raw = pd.DataFrame(rows)
    out = pd.DataFrame({new: raw.get(old, pd.Series(dtype=float)) for old, new in mapping.items()})
    out["date_start"] = _dates(out["date_start"])
    for col in ("lap_duration_s", "sector1_s", "sector2_s", "sector3_s"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out["is_pit_out_lap"] = out["is_pit_out_lap"].fillna(False).astype(bool)
    return out.sort_values(["driver_number", "lap_number"]).reset_index(drop=True)


def stints_to_canonical(rows: list[dict[str, Any]], driver_numbers: list[int]) -> pd.DataFrame:
    columns = ["driver_number", "stint", "lap_start", "lap_end", "compound", "tyre_age_at_start"]
    if not rows:
        return pd.DataFrame(columns=columns)
    raw = pd.DataFrame(rows).rename(columns={"stint_number": "stint"})
    raw = raw[raw["driver_number"].isin(driver_numbers)]
    return raw.reindex(columns=columns).reset_index(drop=True)


def drivers_to_canonical(rows: list[dict[str, Any]]) -> pd.DataFrame:
    raw = pd.DataFrame(rows)
    return pd.DataFrame(
        {
            "driver_number": raw["driver_number"].astype(int),
            "acronym": raw["name_acronym"],
            "full_name": raw["full_name"],
            "team_name": raw.get("team_name"),
            "team_colour": raw.get("team_colour"),
        }
    ).drop_duplicates("driver_number")


def attach_tyres(laps: pd.DataFrame, stints: pd.DataFrame) -> pd.DataFrame:
    """Add stint number, compound and tyre age (in laps) to each lap."""
    out = laps.copy()
    out["stint"] = np.nan
    out["compound"] = None
    out["tyre_age_laps"] = np.nan
    for stint in stints.itertuples():
        lap_end = stint.lap_end if pd.notna(stint.lap_end) else np.inf
        mask = (
            (out["driver_number"] == stint.driver_number)
            & (out["lap_number"] >= stint.lap_start)
            & (out["lap_number"] <= lap_end)
        )
        out.loc[mask, "stint"] = stint.stint
        out.loc[mask, "compound"] = stint.compound
        age0 = stint.tyre_age_at_start if pd.notna(stint.tyre_age_at_start) else np.nan
        out.loc[mask, "tyre_age_laps"] = age0 + out.loc[mask, "lap_number"] - stint.lap_start
    return out


def circuit_from_multiviewer(
    info: dict[str, Any] | None, circuit_key: int, season: int, short_name: str
) -> Circuit:
    if not info:
        raise LookupError(f"No circuit information for circuit {circuit_key}")
    corners = [
        Corner(
            number=int(c["number"]),
            letter=str(c.get("letter") or ""),
            x=float(c["trackPosition"]["x"]),
            y=float(c["trackPosition"]["y"]),
            angle_deg=c.get("angle"),
            distance_m=c["length"] / 10.0 if c.get("length") is not None else None,
        )
        for c in info.get("corners", [])
    ]
    return Circuit(
        circuit_key=circuit_key,
        season=season,
        short_name=short_name,
        outline_x=info["x"],
        outline_y=info["y"],
        corners=corners,
        rotation_deg=float(info.get("rotation") or 0.0),
        marshal_sectors=sorted(
            (int(m["number"]), float(m.get("length") or 0.0) / 10.0)
            for m in info.get("marshalSectors", [])
        ),
    )
