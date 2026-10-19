"""add rate_limit_state table

Revision ID: b2c3d4e5f6a7
Revises: a1c2e3f4d5b6
Create Date: 2026-10-15 16:00:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'a1c2e3f4d5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_state",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("kind", "key", name="uq_rate_limit_kind_key"),
    )
    op.create_index("ix_rate_limit_kind", "rate_limit_state", ["kind"])
    op.create_index("ix_rate_limit_key", "rate_limit_state", ["key"])
    op.create_index("ix_rate_limit_expires", "rate_limit_state", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_rate_limit_expires", table_name="rate_limit_state")
    op.drop_index("ix_rate_limit_key", table_name="rate_limit_state")
    op.drop_index("ix_rate_limit_kind", table_name="rate_limit_state")
    op.drop_table("rate_limit_state")
