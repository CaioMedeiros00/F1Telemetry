"""Core schema: circuits, corners, meetings, sessions, drivers and laps.

Revision ID: 0001
Revises:
Create Date: 2026-10-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "circuit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("circuit_key", sa.Integer(), nullable=False, unique=True),
        sa.Column("short_name", sa.String(100), nullable=False),
        sa.Column("rotation_deg", sa.Float(), nullable=True),
    )
    op.create_table(
        "corner",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "circuit_id",
            sa.Integer(),
            sa.ForeignKey("circuit.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("letter", sa.String(2), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("angle_deg", sa.Float(), nullable=True),
        sa.Column("x", sa.Float(), nullable=True),
        sa.Column("y", sa.Float(), nullable=True),
        sa.UniqueConstraint("circuit_id", "season", "number", "letter"),
    )
    op.create_table(
        "meeting",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("meeting_key", sa.Integer(), nullable=False, unique=True),
        sa.Column("season", sa.Integer(), nullable=False, index=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("circuit_id", sa.Integer(), sa.ForeignKey("circuit.id"), nullable=False),
        sa.Column("country_name", sa.String(100), nullable=True),
        sa.Column("date_start", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "session",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_key", sa.Integer(), nullable=False, unique=True),
        sa.Column(
            "meeting_id",
            sa.Integer(),
            sa.ForeignKey("meeting.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("session_type", sa.String(30), nullable=False),
        sa.Column("date_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "driver",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("acronym", sa.String(3), nullable=False, unique=True),
        sa.Column("full_name", sa.String(100), nullable=False),
    )
    op.create_table(
        "session_driver",
        sa.Column(
            "session_id",
            sa.Integer(),
            sa.ForeignKey("session.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("driver_id", sa.Integer(), sa.ForeignKey("driver.id"), primary_key=True),
        sa.Column("driver_number", sa.Integer(), nullable=False),
        sa.Column("team_name", sa.String(100), nullable=True),
        sa.Column("team_colour", sa.String(6), nullable=True),
        sa.UniqueConstraint("session_id", "driver_number"),
    )
    op.create_table(
        "lap",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Integer(),
            sa.ForeignKey("session.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("driver_id", sa.Integer(), sa.ForeignKey("driver.id"), nullable=False),
        sa.Column("lap_number", sa.Integer(), nullable=False),
        sa.Column("date_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lap_time_s", sa.Float(), nullable=True),
        sa.Column("sector1_s", sa.Float(), nullable=True),
        sa.Column("sector2_s", sa.Float(), nullable=True),
        sa.Column("sector3_s", sa.Float(), nullable=True),
        sa.Column("i1_speed_kmh", sa.Float(), nullable=True),
        sa.Column("i2_speed_kmh", sa.Float(), nullable=True),
        sa.Column("speed_trap_kmh", sa.Float(), nullable=True),
        sa.Column("is_pit_out_lap", sa.Boolean(), nullable=False),
        sa.Column("is_pit_in_lap", sa.Boolean(), nullable=False),
        sa.Column("stint", sa.Integer(), nullable=True),
        sa.Column("compound", sa.String(20), nullable=True),
        sa.Column("tyre_age_laps", sa.Integer(), nullable=True),
        sa.Column("is_valid", sa.Boolean(), nullable=False),
        sa.Column("telemetry_path", sa.String(300), nullable=True),
        sa.UniqueConstraint("session_id", "driver_id", "lap_number"),
    )


def downgrade() -> None:
    for table in ("lap", "session_driver", "driver", "session", "meeting", "corner", "circuit"):
        op.drop_table(table)
