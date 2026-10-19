"""add tenant_id to missions_v2

Revision ID: 0641228b5dd6
Revises: 0130b3f5712d
Create Date: 2026-10-12 15:20:10

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0641228b5dd6'
down_revision: Union[str, Sequence[str], None] = '0130b3f5712d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Idempotent — check first, skip if already present.
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    cols = {c["name"] for c in inspector.get_columns("missions_v2")}
    if "tenant_id" not in cols:
        op.add_column(
            "missions_v2",
            sa.Column("tenant_id", sa.String(length=36), nullable=True),
        )
        op.create_index(
            "ix_missions_v2_tenant_id", "missions_v2", ["tenant_id"],
        )
        # Backfill existing rows to the default tenant
        op.execute("""
            UPDATE missions_v2
            SET tenant_id = (SELECT id FROM tenants WHERE code = 'ug' LIMIT 1)
            WHERE tenant_id IS NULL
              AND EXISTS (SELECT 1 FROM tenants WHERE code = 'ug')
        """)


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    cols = {c["name"] for c in inspector.get_columns("missions_v2")}
    if "tenant_id" in cols:
        op.drop_index("ix_missions_v2_tenant_id", table_name="missions_v2")
        op.drop_column("missions_v2", "tenant_id")
