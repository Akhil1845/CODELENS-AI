"""Add vault_credentials, usage_quotas, and approval gate metadata columns.

Revision ID: 20261227_0001
Revises: 20261226_0001
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261227_0001"
down_revision: str | None = "20261226_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vault_credentials",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("credential_type", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=80), nullable=True),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column(
            "owner_id",
            sa.String(length=64),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "organization_id",
            sa.String(length=64),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "project_id",
            sa.String(length=64),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("encrypted_value", sa.Text(), nullable=False),
        sa.Column("masked_value", sa.String(length=64), nullable=False),
        sa.Column("secret_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=64), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_vault_credentials_credential_type", "vault_credentials", ["credential_type"])
    op.create_index("ix_vault_credentials_owner_id", "vault_credentials", ["owner_id"])
    op.create_index("ix_vault_credentials_organization_id", "vault_credentials", ["organization_id"])
    op.create_index("ix_vault_credentials_project_id", "vault_credentials", ["project_id"])
    op.create_index("ix_vault_credentials_status", "vault_credentials", ["status"])

    op.create_table(
        "usage_quotas",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "project_id",
            sa.String(length=64),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("metric", sa.String(length=64), nullable=False),
        sa.Column("limit_value", sa.Integer(), nullable=False),
        sa.Column("used_value", sa.Integer(), nullable=False),
        sa.Column("window_seconds", sa.Integer(), nullable=True),
        sa.Column("reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("scope", "user_id", "project_id", "metric", name="uq_usage_quota_target"),
    )
    op.create_index("ix_usage_quotas_scope", "usage_quotas", ["scope"])
    op.create_index("ix_usage_quotas_user_id", "usage_quotas", ["user_id"])
    op.create_index("ix_usage_quotas_project_id", "usage_quotas", ["project_id"])
    op.create_index("ix_usage_quotas_metric", "usage_quotas", ["metric"])

    op.add_column("approvals", sa.Column("resource_id", sa.String(length=120), nullable=True))
    op.add_column("approvals", sa.Column("decision_reason", sa.Text(), nullable=True))
    op.add_column("approvals", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("approvals", "expires_at")
    op.drop_column("approvals", "decision_reason")
    op.drop_column("approvals", "resource_id")

    op.drop_index("ix_usage_quotas_metric", table_name="usage_quotas")
    op.drop_index("ix_usage_quotas_project_id", table_name="usage_quotas")
    op.drop_index("ix_usage_quotas_user_id", table_name="usage_quotas")
    op.drop_index("ix_usage_quotas_scope", table_name="usage_quotas")
    op.drop_table("usage_quotas")

    op.drop_index("ix_vault_credentials_status", table_name="vault_credentials")
    op.drop_index("ix_vault_credentials_project_id", table_name="vault_credentials")
    op.drop_index("ix_vault_credentials_organization_id", table_name="vault_credentials")
    op.drop_index("ix_vault_credentials_owner_id", table_name="vault_credentials")
    op.drop_index("ix_vault_credentials_credential_type", table_name="vault_credentials")
    op.drop_table("vault_credentials")
