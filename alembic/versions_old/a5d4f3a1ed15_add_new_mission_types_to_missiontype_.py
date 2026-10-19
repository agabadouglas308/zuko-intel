"""add new mission types to missiontype enum

Revision ID: a5d4f3a1ed15
Revises: 58e6ea8ded28
Create Date: 2026-10-02 01:15:00.285258

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a5d4f3a1ed15'
down_revision: Union[str, Sequence[str], None] = '58e6ea8ded28'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
