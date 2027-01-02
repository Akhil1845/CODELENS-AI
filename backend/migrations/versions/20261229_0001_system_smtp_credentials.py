"""Add system_smtp_credentials table for encrypted system Gmail SMTP storage.

Revision ID: 20261229_0001
Revises: 20261228_0002
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261229_0001"
down_revision: str | None = "20261228_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "system_smtp_credentials",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("provider", sa.String(length=64), nullable=False, server_default="gmail"),
        sa.Column("sender_email", sa.String(length=255), nullable=False, unique=True),
        sa.Column("smtp_host", sa.String(length=255), nullable=False, server_default="smtp.gmail.com"),
        sa.Column("smtp_port", sa.Integer(), nullable=False, server_default="465"),
        sa.Column("use_ssl", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("use_starttls", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("encrypted_password", sa.Text(), nullable=False),
        sa.Column("masked_password", sa.String(length=64), nullable=False),
        sa.Column("secret_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_by", sa.String(length=64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_system_smtp_credentials_provider", "system_smtp_credentials", ["provider"])
    op.create_index("ix_system_smtp_credentials_status", "system_smtp_credentials", ["status"])


def downgrade() -> None:
    op.drop_index("ix_system_smtp_credentials_status", table_name="system_smtp_credentials")
    op.drop_index("ix_system_smtp_credentials_provider", table_name="system_smtp_credentials")
    op.drop_table("system_smtp_credentials")
