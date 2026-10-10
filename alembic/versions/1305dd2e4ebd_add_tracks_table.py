"""add tracks table

Revision ID: 1305dd2e4ebd
Revises: a97a295ef60e
Create Date: 2026-10-10 17:37:15

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '1305dd2e4ebd'
down_revision: Union[str, Sequence[str], None] = 'a97a295ef60e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tracks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("object_class", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True),
                  server_default=sa.func.now()),
        sa.Column("last_seen", sa.DateTime(timezone=True)),
        sa.Column("update_count", sa.Integer(), server_default="0"),
        sa.Column("threat_level", sa.String(length=32), nullable=True),
        sa.Column("threat_score", sa.Float(), server_default="0.0"),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lng", sa.Float(), nullable=True),
        sa.Column("alt_msl", sa.Float(), nullable=True),
        sa.Column("local_x", sa.Float(), nullable=True),
        sa.Column("local_y", sa.Float(), nullable=True),
        sa.Column("local_z", sa.Float(), nullable=True),
        sa.Column("heading_deg", sa.Float(), nullable=True),
        sa.Column("speed_mps", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Float(), server_default="0.0"),
        sa.Column("event_ids", sa.JSON(), nullable=True),
        sa.Column("sensor_ids", sa.JSON(), nullable=True),
        sa.Column("mission_id", sa.String(length=36), nullable=True),
        sa.Column("decision_id", sa.String(length=36), nullable=True),
        sa.Column("rank_score", sa.Float(), server_default="0.0"),
        sa.Column("rank_reasons", sa.JSON(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_tracks_object_class", "tracks", ["object_class"])
    op.create_index("ix_tracks_status", "tracks", ["status"])
    op.create_index("ix_tracks_last_seen", "tracks", ["last_seen"])
    op.create_index("ix_tracks_mission_id", "tracks", ["mission_id"])
    op.create_index("ix_tracks_decision_id", "tracks", ["decision_id"])


def downgrade() -> None:
    op.drop_index("ix_tracks_decision_id", table_name="tracks")
    op.drop_index("ix_tracks_mission_id", table_name="tracks")
    op.drop_index("ix_tracks_last_seen", table_name="tracks")
    op.drop_index("ix_tracks_status", table_name="tracks")
    op.drop_index("ix_tracks_object_class", table_name="tracks")
    op.drop_table("tracks")
