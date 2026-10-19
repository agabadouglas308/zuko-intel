"""widen sso_configs.client_secret to TEXT for encrypted storage

Revision ID: a1c2e3f4d5b6
Revises: 0c7d54769cc8
Create Date: 2026-10-15 15:30:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'a1c2e3f4d5b6'
down_revision: Union[str, Sequence[str], None] = '0c7d54769cc8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "sso_configs", "client_secret",
        existing_type=sa.String(length=255),
        type_=sa.Text(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "sso_configs", "client_secret",
        existing_type=sa.Text(),
        type_=sa.String(length=255),
        existing_nullable=False,
    )
