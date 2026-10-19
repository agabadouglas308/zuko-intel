"""add RESPONSE to missiontype enum

Revision ID: ee642bb84099
Revises: 77926aa44104
Create Date: 2026-10-03 13:47:53.704428

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ee642bb84099'
down_revision: Union[str, Sequence[str], None] = '77926aa44104'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add RESPONSE to the missiontype enum."""
    op.execute("ALTER TYPE missiontype ADD VALUE IF NOT EXISTS 'RESPONSE'")

def downgrade() -> None:
    """PostgreSQL cannot remove enum values without recreating the type."""
    pass
