"""add embedding model to ingestion jobs and create usage events

Revision ID: 20261127_01
Revises: 20260421_02
Create Date: 2026-11-27 00:00:00
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20261127_01"
down_revision = "20260421_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ingestion_jobs", sa.Column("embedding_model", sa.String(length=160), nullable=True))
    op.execute("UPDATE ingestion_jobs SET embedding_model = 'openai:text-embedding-3-small'")
    op.alter_column("ingestion_jobs", "embedding_model", existing_type=sa.String(length=160), nullable=False)

    op.create_table(
        "usage_events",
        sa.Column("event_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_hash", sa.String(length=128), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_usage_events_user_kind", "usage_events", ["user_hash", "kind"])

    # Mantem o consumo de chat ja registrado
    op.execute(
        "INSERT INTO usage_events (user_hash, kind, tokens, created_at) "
        "SELECT user_hash, 'chat', total_tokens, created_at FROM chat_messages "
        "WHERE role = 'assistant' AND status = 'completed' AND total_tokens > 0"
    )


def downgrade() -> None:
    op.drop_index("ix_usage_events_user_kind", table_name="usage_events")
    op.drop_table("usage_events")
    op.drop_column("ingestion_jobs", "embedding_model")
