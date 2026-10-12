"""add tenant_id to missions_v2

Revision ID: 0130b3f5712d
Revises: de65eead8a1a
Create Date: 2026-10-12 15:12:59

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0130b3f5712d'
down_revision: Union[str, Sequence[str], None] = 'de65eead8a1a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "missions_v2",
        sa.Column("tenant_id", sa.String(length=36), nullable=True),
    )
    op.create_index("ix_missions_v2_tenant_id", "missions_v2", ["tenant_id"])

    # Backfill existing missions to the default tenant so the
    # scoping layer has something to filter on.
    op.execute("""
        UPDATE missions_v2
        SET tenant_id = (SELECT id FROM tenants WHERE code = 'ug' LIMIT 1)
        WHERE tenant_id IS NULL
          AND EXISTS (SELECT 1 FROM tenants WHERE code = 'ug')
    """)


def downgrade() -> None:
    op.drop_index("ix_missions_v2_tenant_id", table_name="missions_v2")
    op.drop_column("missions_v2", "tenant_id")
