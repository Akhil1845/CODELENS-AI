"""Add llm_usage column to agent_executions for persisted token/cost metering (REQ-21).

Revision ID: 20270101_0003
Revises: 20270101_0002
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20270101_0003"
down_revision: str | None = "20270101_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_executions", sa.Column("llm_usage", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_executions", "llm_usage")
