"""effector releases (dry-run by default)

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-10-28 15:45:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'effector_releases',
        sa.Column('id', sa.String(length=36), primary_key=True, nullable=False),
        sa.Column('mission_id', sa.String(length=36), nullable=False),
        sa.Column('effector_id', sa.String(length=64), nullable=False),
        sa.Column('target', sa.JSON(), nullable=False),
        sa.Column('duration_s', sa.Float(), nullable=False, server_default='0'),
        sa.Column('state', sa.String(length=24), nullable=False, server_default='pending_approval'),
        sa.Column('requested_by', sa.String(length=255), nullable=False),
        sa.Column('authorized_by', sa.String(length=255), nullable=True),
        sa.Column('approval_request_id', sa.String(length=36), nullable=True),
        sa.Column('simulated', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('detail', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_effector_releases_mission_id', 'effector_releases', ['mission_id'])
    op.create_index('ix_effector_releases_state', 'effector_releases', ['state'])
    op.create_index('ix_effector_releases_approval_request_id', 'effector_releases', ['approval_request_id'])


def downgrade() -> None:
    op.drop_index('ix_effector_releases_approval_request_id', table_name='effector_releases')
    op.drop_index('ix_effector_releases_state', table_name='effector_releases')
    op.drop_index('ix_effector_releases_mission_id', table_name='effector_releases')
    op.drop_table('effector_releases')
