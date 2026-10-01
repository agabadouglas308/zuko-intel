"""add perception_events table

Revision ID: 77926aa44104
Revises: a5d4f3a1ed15
Create Date: 2026-10-02 01:28:00.483781

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '77926aa44104'
down_revision: Union[str, Sequence[str], None] = 'a5d4f3a1ed15'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the perception_events table."""
    op.create_table(
        "perception_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("timestamp", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("sensor_id", sa.String(length=64), nullable=False),
        sa.Column("sensor_type", sa.String(length=32), nullable=False),
        sa.Column("object_class", sa.String(length=64), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("local_x", sa.Float(), nullable=True),
        sa.Column("local_y", sa.Float(), nullable=True),
        sa.Column("local_z", sa.Float(), nullable=True),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lng", sa.Float(), nullable=True),
        sa.Column("alt_msl", sa.Float(), nullable=True),
        sa.Column("heading_deg", sa.Float(), nullable=True),
        sa.Column("speed_mps", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False,
                  server_default="new"),
        sa.Column("threat_level", sa.String(length=32), nullable=True),
        sa.Column("threat_score", sa.Float(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("mission_id", sa.String(length=36), nullable=True),
        sa.Column("vehicle_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
    )
    op.create_index("ix_perception_events_timestamp",
                    "perception_events", ["timestamp"])
    op.create_index("ix_perception_events_sensor_id",
                    "perception_events", ["sensor_id"])
    op.create_index("ix_perception_events_object_class",
                    "perception_events", ["object_class"])
    op.create_index("ix_perception_events_status",
                    "perception_events", ["status"])
    op.create_index("ix_perception_events_mission_id",
                    "perception_events", ["mission_id"])

def downgrade() -> None:
    """Drop the perception_events table."""
    op.drop_index("ix_perception_events_mission_id",
                  table_name="perception_events")
    op.drop_index("ix_perception_events_status",
                  table_name="perception_events")
    op.drop_index("ix_perception_events_object_class",
                  table_name="perception_events")
    op.drop_index("ix_perception_events_sensor_id",
                  table_name="perception_events")
    op.drop_index("ix_perception_events_timestamp",
                  table_name="perception_events")
    op.drop_table("perception_events")
