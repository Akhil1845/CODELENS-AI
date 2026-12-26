"""Add organization memberships and normalized chat messages.

Revision ID: 20261224_0001
Revises: 20261223_0001
Create Date: 2026-12-24
"""

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op

revision: str = "20261224_0001"
down_revision: str | None = "20261223_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "organization_memberships",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "organization_id",
            sa.String(length=64),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(length=64),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "organization_id", "user_id", name="uq_organization_membership"
        ),
    )
    op.create_index(
        "ix_organization_memberships_organization_id",
        "organization_memberships",
        ["organization_id"],
    )
    op.create_index(
        "ix_organization_memberships_user_id",
        "organization_memberships",
        ["user_id"],
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.String(length=64),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_chat_messages_conversation_id", "chat_messages", ["conversation_id"]
    )

    connection = op.get_bind()
    now = datetime.now(UTC)
    membership_rows = connection.execute(
        sa.text(
            "SELECT id, organization_id, role FROM users "
            "WHERE organization_id IS NOT NULL"
        )
    )
    memberships = sa.table(
        "organization_memberships",
        sa.column("id", sa.String),
        sa.column("organization_id", sa.String),
        sa.column("user_id", sa.String),
        sa.column("role", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    for row in membership_rows:
        connection.execute(
            memberships.insert().values(
                id=uuid.uuid4().hex,
                organization_id=row.organization_id,
                user_id=row.id,
                role=row.role,
                created_at=now,
            )
        )

    conversations = connection.execute(
        sa.text("SELECT id, messages FROM conversations WHERE messages IS NOT NULL")
    )
    chat_messages = sa.table(
        "chat_messages",
        sa.column("id", sa.String),
        sa.column("conversation_id", sa.String),
        sa.column("role", sa.String),
        sa.column("content", sa.Text),
        sa.column("citations", sa.JSON),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    for conversation in conversations:
        legacy_messages = conversation.messages
        if isinstance(legacy_messages, str):
            try:
                legacy_messages = json.loads(legacy_messages)
            except json.JSONDecodeError:
                continue
        if not isinstance(legacy_messages, list):
            continue
        message_offset = 0
        for message in legacy_messages:
            if not isinstance(message, dict):
                continue
            role = message.get("role")
            content = message.get("content")
            if not isinstance(role, str) or not isinstance(content, str):
                continue
            citations = message.get("citations", [])
            connection.execute(
                chat_messages.insert().values(
                    id=uuid.uuid4().hex,
                    conversation_id=conversation.id,
                    role=role[:16],
                    content=content,
                    citations=citations if isinstance(citations, list) else [],
                    created_at=now + timedelta(microseconds=message_offset),
                )
            )
            message_offset += 1


def downgrade() -> None:
    op.drop_index("ix_chat_messages_conversation_id", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index(
        "ix_organization_memberships_user_id", table_name="organization_memberships"
    )
    op.drop_index(
        "ix_organization_memberships_organization_id",
        table_name="organization_memberships",
    )
    op.drop_table("organization_memberships")
