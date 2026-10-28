"""multi-signature approvals

Revision ID: c3d4e5f6a7b8
Revises: 881a1505ad9c
Create Date: 2026-10-28 15:30:00.000000

Adds the optional multi-signature workflow used by commander-gated
responses. Existing rows keep a single signature, so behaviour is
unchanged for non-reactive actions.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = '881a1505ad9c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'approval_requests',
        sa.Column('required_signatures', sa.Integer(), nullable=False, server_default='1'),
    )
    op.add_column(
        'approval_requests',
        sa.Column('required_roles', sa.JSON(), nullable=True),
    )
    op.create_table(
        'approval_signatures',
        sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
        sa.Column('request_id', sa.String(length=36), nullable=False),
        sa.Column('user_id', sa.String(length=255), nullable=False),
        sa.Column('role', sa.String(length=50), nullable=False),
        sa.Column('decision', sa.String(length=20), nullable=False),
        sa.Column('comment', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.UniqueConstraint('request_id', 'user_id', name='uq_approval_sig_user'),
    )
    op.create_index('ix_approval_signatures_request_id', 'approval_signatures', ['request_id'])
    op.create_index('ix_approval_signatures_user_id', 'approval_signatures', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_approval_signatures_user_id', table_name='approval_signatures')
    op.drop_index('ix_approval_signatures_request_id', table_name='approval_signatures')
    op.drop_table('approval_signatures')
    op.drop_column('approval_requests', 'required_roles')
    op.drop_column('approval_requests', 'required_signatures')
