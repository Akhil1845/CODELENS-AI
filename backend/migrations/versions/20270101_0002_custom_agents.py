"""Add custom_agents table for persisted declarative agent definitions (REQ-47).

Revision ID: 20270101_0002
Revises: 20261223_0001
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20270101_0002"
down_revision: str | None = "20261223_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "custom_agents",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("agent_id", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("definition", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("agent_id", name="uq_custom_agents_agent_id"),
    )
    op.create_index("ix_custom_agents_agent_id", "custom_agents", ["agent_id"])


def downgrade() -> None:
    op.drop_index("ix_custom_agents_agent_id", table_name="custom_agents")
    op.drop_table("custom_agents")
