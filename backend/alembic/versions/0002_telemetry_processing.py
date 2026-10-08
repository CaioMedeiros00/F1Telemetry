"""Telemetry processing: track sections, lap timing-window metadata, session processing state.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LAP_COLUMNS = [
    sa.Column("invalid_reason", sa.String(30), nullable=True),
    sa.Column("start_time", sa.DateTime(timezone=True), nullable=True),
    sa.Column("start_source", sa.String(20), nullable=True),
    sa.Column("distance_m", sa.Float(), nullable=True),
    sa.Column("n_samples", sa.Integer(), nullable=True),
    sa.Column("max_gap_s", sa.Float(), nullable=True),
]
SESSION_COLUMNS = [
    sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("reference_distance_m", sa.Float(), nullable=True),
    sa.Column("telemetry_dir", sa.String(300), nullable=True),
]


def upgrade() -> None:
    op.create_table(
        "track_section",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "circuit_id",
            sa.Integer(),
            sa.ForeignKey("circuit.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("section_index", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(30), nullable=False),
        sa.Column("corner_numbers", sa.String(60), nullable=False),
        sa.Column("start_ref_m", sa.Float(), nullable=False),
        sa.Column("gate_x", sa.Float(), nullable=False),
        sa.Column("gate_y", sa.Float(), nullable=False),
        sa.Column("gate_dx", sa.Float(), nullable=False),
        sa.Column("gate_dy", sa.Float(), nullable=False),
        sa.Column("reference_session_key", sa.Integer(), nullable=True),
        sa.UniqueConstraint("circuit_id", "season", "section_index"),
    )
    with op.batch_alter_table("lap") as batch:
        for column in LAP_COLUMNS:
            batch.add_column(column)
    with op.batch_alter_table("session") as batch:
        for column in SESSION_COLUMNS:
            batch.add_column(column)


def downgrade() -> None:
    with op.batch_alter_table("session") as batch:
        for column in SESSION_COLUMNS:
            batch.drop_column(column.name)
    with op.batch_alter_table("lap") as batch:
        for column in LAP_COLUMNS:
            batch.drop_column(column.name)
    op.drop_table("track_section")
