"""add policy templates and versions

Revision ID: cace2662e118
Revises: cb6496db4cf2
Create Date: 2026-10-05 12:30:12.408316

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cace2662e118'
down_revision: Union[str, Sequence[str], None] = 'cb6496db4cf2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create policy_templates and policy_versions tables."""
    op.create_table(
        "policy_templates",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("active", sa.Integer(), nullable=True, server_default="1"),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_policy_templates_name", "policy_templates", ["name"])

    op.create_table(
        "policy_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("policy_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_policy_versions_policy_id",
                    "policy_versions", ["policy_id"])
    op.create_index("ix_policy_versions_created_at",
                    "policy_versions", ["created_at"])

def downgrade() -> None:
    """Drop policy_versions and policy_templates."""
    op.drop_index("ix_policy_versions_created_at", table_name="policy_versions")
    op.drop_index("ix_policy_versions_policy_id", table_name="policy_versions")
    op.drop_table("policy_versions")
    op.drop_index("ix_policy_templates_name", table_name="policy_templates")
    op.drop_table("policy_templates")
