"""
EKIA v3 upgrades:
- Add 'demo' value to user_role enum
- Add document persistence (raw_text), content_hash, access_level, category, is_demo, embedding_model
- Add embedding_model to document_chunks + pgvector HNSW cosine index + PostgreSQL GIN full-text index
- Widen audit_events.resource_id from VARCHAR(36) to VARCHAR(255)
- Make tool_executions.message_id nullable, add user_id + index
- Add llm_usage_logs table (persistent quotas + real operational metrics)
- Add agent_approvals table (human-in-the-loop approval queue)

Revision ID: 002_ekia_v3_upgrades
Revises: 001_initial
Create Date: 2026-12-07 00:00:00
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "002_ekia_v3_upgrades"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add 'demo' role to user_role enum (idempotent in PG 16)
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'demo'")

    # 2. Enhance documents table for DB persistence, ACLs, deduplication, and embedding versioning
    op.add_column("documents", sa.Column("category", sa.String(100), nullable=True, server_default="General"))
    op.add_column("documents", sa.Column("access_level", sa.String(32), nullable=False, server_default="internal"))
    op.add_column("documents", sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("documents", sa.Column("content_hash", sa.String(64), nullable=True))
    op.add_column("documents", sa.Column("raw_text", sa.Text(), nullable=True))
    op.add_column("documents", sa.Column("embedding_model", sa.String(120), nullable=True))
    op.create_index("ix_documents_access_level", "documents", ["access_level"])
    op.create_index("ix_documents_content_hash", "documents", ["content_hash"])
    op.create_index("ix_documents_uploaded_by", "documents", ["uploaded_by"])

    # 3. Enhance document_chunks with embedding_model, HNSW vector index, and GIN FTS index
    op.add_column("document_chunks", sa.Column("embedding_model", sa.String(120), nullable=True))
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_document_chunks_embedding_hnsw "
        "ON document_chunks USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_document_chunks_content_fts "
        "ON document_chunks USING gin (to_tsvector('english', content))"
    )

    # 4. Fix audit_events.resource_id truncation bug (36 -> 255)
    op.alter_column(
        "audit_events",
        "resource_id",
        existing_type=sa.String(36),
        type_=sa.String(255),
        existing_nullable=True,
    )

    # 5. Update tool_executions to support standalone tool executions and indexing
    op.alter_column("tool_executions", "message_id", existing_type=sa.String(36), nullable=True)
    op.add_column(
        "tool_executions",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_tool_executions_message_id", "tool_executions", ["message_id"])
    op.create_index("ix_tool_executions_user_id", "tool_executions", ["user_id"])

    # 6. Create llm_usage_logs table
    op.create_table(
        "llm_usage_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("operation", sa.String(50), nullable=False, server_default="chat"),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="success"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_llm_usage_logs_user_id", "llm_usage_logs", ["user_id"])
    op.create_index("ix_llm_usage_logs_created_at", "llm_usage_logs", ["created_at"])

    # 7. Create agent_approvals table for HITL
    op.execute(
        "DO $$ BEGIN "
        "CREATE TYPE approval_status AS ENUM ('pending', 'approved', 'rejected', 'executed'); "
        "EXCEPTION WHEN duplicate_object THEN null; END $$;"
    )
    op.create_table(
        "agent_approvals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("tool_name", sa.String(100), nullable=False),
        sa.Column("arguments", postgresql.JSONB, nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM("pending", "approved", "rejected", "executed", name="approval_status", create_type=False),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("execution_result", postgresql.JSONB, nullable=True),
        sa.Column("reviewed_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_approvals_user_id", "agent_approvals", ["user_id"])
    op.create_index("ix_agent_approvals_status", "agent_approvals", ["status"])
    op.create_index("ix_agent_approvals_created_at", "agent_approvals", ["created_at"])


def downgrade() -> None:
    op.drop_table("agent_approvals")
    op.execute("DROP TYPE IF EXISTS approval_status")
    op.drop_table("llm_usage_logs")
    op.drop_index("ix_tool_executions_user_id", table_name="tool_executions")
    op.drop_index("ix_tool_executions_message_id", table_name="tool_executions")
    op.drop_column("tool_executions", "user_id")
    op.alter_column("tool_executions", "message_id", existing_type=sa.String(36), nullable=False)
    op.alter_column("audit_events", "resource_id", existing_type=sa.String(255), type_=sa.String(36), existing_nullable=True)
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_content_fts")
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_embedding_hnsw")
    op.drop_column("document_chunks", "embedding_model")
    op.drop_index("ix_documents_uploaded_by", table_name="documents")
    op.drop_index("ix_documents_content_hash", table_name="documents")
    op.drop_index("ix_documents_access_level", table_name="documents")
    op.drop_column("documents", "embedding_model")
    op.drop_column("documents", "raw_text")
    op.drop_column("documents", "content_hash")
    op.drop_column("documents", "is_demo")
    op.drop_column("documents", "access_level")
    op.drop_column("documents", "category")
