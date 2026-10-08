"""Analysis: lap track status / representative flag and per-section corner features.

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FEATURES = (
    "approach_speed_kmh",
    "entry_speed_kmh",
    "apex_speed_kmh",
    "apex_offset_m",
    "exit_speed_kmh",
    "end_speed_kmh",
    "brake_to_apex_m",
    "braking_time_s",
    "max_decel_ms2",
    "throttle_pickup_m",
    "full_throttle_m",
    "exit_accel_ms2",
    "mean_throttle_pct",
)


def upgrade() -> None:
    with op.batch_alter_table("lap") as batch:
        batch.add_column(sa.Column("track_status", sa.String(20), nullable=True))
        batch.add_column(
            sa.Column("is_representative", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    op.create_table(
        "section_feature",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "lap_id", sa.Integer(), sa.ForeignKey("lap.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "section_id",
            sa.Integer(),
            sa.ForeignKey("track_section.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("track_status", sa.String(20), nullable=True),
        sa.Column("section_time_s", sa.Float(), nullable=False),
        sa.Column("corner_type", sa.String(10), nullable=True),
        sa.Column("has_speed_minimum", sa.Boolean(), nullable=True),
        *(sa.Column(name, sa.Float(), nullable=True) for name in FEATURES),
        sa.Column("brake_used", sa.Boolean(), nullable=True),
        sa.Column("min_gear", sa.Integer(), nullable=True),
        sa.Column("n_samples", sa.Integer(), nullable=True),
        sa.Column("max_gap_s", sa.Float(), nullable=True),
        sa.UniqueConstraint("lap_id", "section_id"),
    )
    op.create_index("ix_section_feature_lap_id", "section_feature", ["lap_id"])


def downgrade() -> None:
    op.drop_index("ix_section_feature_lap_id", "section_feature")
    op.drop_table("section_feature")
    with op.batch_alter_table("lap") as batch:
        batch.drop_column("is_representative")
        batch.drop_column("track_status")
