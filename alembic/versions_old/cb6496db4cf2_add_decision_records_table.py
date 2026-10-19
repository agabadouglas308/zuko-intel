"""add decision_records table

Revision ID: cb6496db4cf2
Revises: ee642bb84099
Create Date: 2026-10-05 11:13:15.233882

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cb6496db4cf2'
down_revision: Union[str, Sequence[str], None] = 'ee642bb84099'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the decision_records table."""
    op.create_table(
        "decision_records",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("decision_id", sa.String(length=36), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("mission_id", sa.String(length=36), nullable=True),
        sa.Column("perception_event_id", sa.String(length=36), nullable=True),
        sa.Column("node_type", sa.String(length=50), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_decision_records_decision_id",
                    "decision_records", ["decision_id"])
    op.create_index("ix_decision_records_mission_id",
                    "decision_records", ["mission_id"])
    op.create_index("ix_decision_records_perception_event_id",
                    "decision_records", ["perception_event_id"])
    op.create_index("ix_decision_records_node_type",
                    "decision_records", ["node_type"])
    op.create_index("ix_decision_records_timestamp",
                    "decision_records", ["timestamp"])

def downgrade() -> None:
    """Drop the decision_records table."""
    op.drop_index("ix_decision_records_timestamp",
                  table_name="decision_records")
    op.drop_index("ix_decision_records_node_type",
                  table_name="decision_records")
    op.drop_index("ix_decision_records_perception_event_id",
                  table_name="decision_records")
    op.drop_index("ix_decision_records_mission_id",
                  table_name="decision_records")
    op.drop_index("ix_decision_records_decision_id",
                  table_name="decision_records")
    op.drop_table("decision_records")
