"""add tenants table and user.tenant_id

Revision ID: de65eead8a1a
Revises: 1305dd2e4ebd
Create Date: 2026-10-12 15:03:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'de65eead8a1a'
down_revision: Union[str, Sequence[str], None] = '1305dd2e4ebd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create the tenants table
    op.create_table(
        "tenants",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("nation_pack_id", sa.String(length=64), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_tenants_code", "tenants", ["code"], unique=True)
    op.create_index("ix_tenants_status", "tenants", ["status"])

    # Add user.tenant_id
    op.add_column("users", sa.Column("tenant_id", sa.String(length=36), nullable=True))
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_users_tenant_id", table_name="users")
    op.drop_column("users", "tenant_id")
    op.drop_index("ix_tenants_status", table_name="tenants")
    op.drop_index("ix_tenants_code", table_name="tenants")
    op.drop_table("tenants")
