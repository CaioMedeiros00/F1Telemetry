"""ORM models for the relational part of the hybrid storage.

PostgreSQL holds metadata, per-lap timing and (in later phases) features, model runs and
predictions. High-frequency telemetry samples live in Parquet files referenced by
``Lap.telemetry_path``. OpenF1 keys (``circuit_key``, ``meeting_key``, ``session_key``) are
stored as unique natural keys so ingestion is idempotent.
"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Circuit(Base):
    __tablename__ = "circuit"

    id: Mapped[int] = mapped_column(primary_key=True)
    circuit_key: Mapped[int] = mapped_column(Integer, unique=True)
    short_name: Mapped[str] = mapped_column(String(100))
    rotation_deg: Mapped[float | None] = mapped_column(Float)
    # Track outline for maps: {"x": [...], "y": [...]} in decimetres, start/finish line first.
    outline: Mapped[dict | None] = mapped_column(JSON)

    corners: Mapped[list["Corner"]] = relationship(back_populates="circuit")


class Corner(Base):
    """A numbered corner. Layouts can change between seasons, hence ``season``."""

    __tablename__ = "corner"
    __table_args__ = (UniqueConstraint("circuit_id", "season", "number", "letter"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    circuit_id: Mapped[int] = mapped_column(ForeignKey("circuit.id", ondelete="CASCADE"))
    season: Mapped[int] = mapped_column(Integer)
    number: Mapped[int] = mapped_column(Integer)
    letter: Mapped[str] = mapped_column(String(2), default="")
    distance_m: Mapped[float] = mapped_column(Float)
    angle_deg: Mapped[float | None] = mapped_column(Float)
    x: Mapped[float | None] = mapped_column(Float)
    y: Mapped[float | None] = mapped_column(Float)

    circuit: Mapped[Circuit] = relationship(back_populates="corners")


class Meeting(Base):
    """A race weekend (OpenF1 'meeting')."""

    __tablename__ = "meeting"

    id: Mapped[int] = mapped_column(primary_key=True)
    meeting_key: Mapped[int] = mapped_column(Integer, unique=True)
    season: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(150))
    circuit_id: Mapped[int] = mapped_column(ForeignKey("circuit.id"))
    country_name: Mapped[str | None] = mapped_column(String(100))
    date_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class F1Session(Base):
    """A single session (practice, qualifying, sprint, race)."""

    __tablename__ = "session"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_key: Mapped[int] = mapped_column(Integer, unique=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("meeting.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(50))
    session_type: Mapped[str] = mapped_column(String(30))
    date_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    date_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when the telemetry pipeline has processed the session.
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reference_distance_m: Mapped[float | None] = mapped_column(Float)
    telemetry_dir: Mapped[str | None] = mapped_column(String(300))

    meeting: Mapped[Meeting] = relationship()


class TrackSection(Base):
    """A corner (or corner complex) section, delimited by physical gates on the track.

    Defined once per circuit and season from a reference lap so that every lap of every
    session at that circuit is split at the same places. The section ends where the next
    section's gate is (the last one ends at the start/finish line).
    """

    __tablename__ = "track_section"
    __table_args__ = (UniqueConstraint("circuit_id", "season", "section_index"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    circuit_id: Mapped[int] = mapped_column(ForeignKey("circuit.id", ondelete="CASCADE"))
    season: Mapped[int] = mapped_column(Integer)
    section_index: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(30))
    corner_numbers: Mapped[str] = mapped_column(String(60))  # comma-separated, e.g. "10,11"
    start_ref_m: Mapped[float] = mapped_column(Float)
    gate_x: Mapped[float] = mapped_column(Float)
    gate_y: Mapped[float] = mapped_column(Float)
    gate_dx: Mapped[float] = mapped_column(Float)
    gate_dy: Mapped[float] = mapped_column(Float)
    reference_session_key: Mapped[int | None] = mapped_column(Integer)


class Driver(Base):
    __tablename__ = "driver"

    id: Mapped[int] = mapped_column(primary_key=True)
    acronym: Mapped[str] = mapped_column(String(3), unique=True)
    full_name: Mapped[str] = mapped_column(String(100))


class SessionDriver(Base):
    """Driver participation in a session; car number and team can differ per session."""

    __tablename__ = "session_driver"
    __table_args__ = (UniqueConstraint("session_id", "driver_number"),)

    session_id: Mapped[int] = mapped_column(
        ForeignKey("session.id", ondelete="CASCADE"), primary_key=True
    )
    driver_id: Mapped[int] = mapped_column(ForeignKey("driver.id"), primary_key=True)
    driver_number: Mapped[int] = mapped_column(Integer)
    team_name: Mapped[str | None] = mapped_column(String(100))
    team_colour: Mapped[str | None] = mapped_column(String(6))


class Lap(Base):
    __tablename__ = "lap"
    __table_args__ = (UniqueConstraint("session_id", "driver_id", "lap_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("session.id", ondelete="CASCADE"))
    driver_id: Mapped[int] = mapped_column(ForeignKey("driver.id"))
    lap_number: Mapped[int] = mapped_column(Integer)
    date_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lap_time_s: Mapped[float | None] = mapped_column(Float)
    sector1_s: Mapped[float | None] = mapped_column(Float)
    sector2_s: Mapped[float | None] = mapped_column(Float)
    sector3_s: Mapped[float | None] = mapped_column(Float)
    i1_speed_kmh: Mapped[float | None] = mapped_column(Float)
    i2_speed_kmh: Mapped[float | None] = mapped_column(Float)
    speed_trap_kmh: Mapped[float | None] = mapped_column(Float)
    is_pit_out_lap: Mapped[bool] = mapped_column(Boolean, default=False)
    is_pit_in_lap: Mapped[bool] = mapped_column(Boolean, default=False)
    stint: Mapped[int | None] = mapped_column(Integer)
    compound: Mapped[str | None] = mapped_column(String(20))
    tyre_age_laps: Mapped[int | None] = mapped_column(Integer)
    # False when the lap is unsuitable for analysis (pit in/out, incomplete, flagged...).
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    invalid_reason: Mapped[str | None] = mapped_column(String(30))
    telemetry_path: Mapped[str | None] = mapped_column(String(300))
    # Precise lap start (start/finish-line crossing) and telemetry-window quality.
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    start_source: Mapped[str | None] = mapped_column(String(20))
    distance_m: Mapped[float | None] = mapped_column(Float)
    n_samples: Mapped[int | None] = mapped_column(Integer)
    max_gap_s: Mapped[float | None] = mapped_column(Float)
