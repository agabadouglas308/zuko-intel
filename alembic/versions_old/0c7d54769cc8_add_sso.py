"""add sso_configs and user auth source columns

Revision ID: 0c7d54769cc8
Revises: 0641228b5dd6
Create Date: 2026-10-12 16:32:10

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0c7d54769cc8'
down_revision: Union[str, Sequence[str], None] = '0641228b5dd6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "sso_configs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("issuer", sa.String(length=255), nullable=False),
        sa.Column("client_id", sa.String(length=255), nullable=False),
        sa.Column("client_secret", sa.String(length=255), nullable=False),
        sa.Column("redirect_uri", sa.String(length=255), nullable=False),
        sa.Column("email_domain", sa.String(length=128), nullable=False),
        sa.Column("default_role", sa.String(length=50), server_default="operator"),
        sa.Column("role_mapping", sa.JSON(), nullable=True),
        sa.Column("auto_provision", sa.Integer(), server_default="1"),
        sa.Column("active", sa.Integer(), server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_sso_configs_tenant_id", "sso_configs", ["tenant_id"])
    op.create_index("ix_sso_configs_issuer", "sso_configs", ["issuer"], unique=True)
    op.create_index("ix_sso_configs_email_domain", "sso_configs", ["email_domain"])
    op.create_index("ix_sso_configs_active", "sso_configs", ["active"])

    # User columns for SSO
    op.add_column("users", sa.Column("auth_source", sa.String(length=16),
                                     nullable=False, server_default="local"))
    op.add_column("users", sa.Column("sso_subject", sa.String(length=255),
                                     nullable=True))
    op.add_column("users", sa.Column("sso_issuer", sa.String(length=255),
                                     nullable=True))
    op.create_index("ix_users_auth_source", "users", ["auth_source"])
    op.create_index("ix_users_sso_subject", "users", ["sso_subject"])
    op.create_index("ix_users_sso_issuer", "users", ["sso_issuer"])


def downgrade() -> None:
    op.drop_index("ix_users_sso_issuer", table_name="users")
    op.drop_index("ix_users_sso_subject", table_name="users")
    op.drop_index("ix_users_auth_source", table_name="users")
    op.drop_column("users", "sso_issuer")
    op.drop_column("users", "sso_subject")
    op.drop_column("users", "auth_source")
    op.drop_index("ix_sso_configs_active", table_name="sso_configs")
    op.drop_index("ix_sso_configs_email_domain", table_name="sso_configs")
    op.drop_index("ix_sso_configs_issuer", table_name="sso_configs")
    op.drop_index("ix_sso_configs_tenant_id", table_name="sso_configs")
    op.drop_table("sso_configs")
