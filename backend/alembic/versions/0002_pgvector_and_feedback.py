"""Add pgvector extension, sop_documents table, and alert feedback columns.

Revision ID: 0002_pgvector_and_feedback
Revises: 0001_initial_schema
Create Date: 2026-12-02 00:00:00.000000
"""
from __future__ import annotations
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0002_pgvector_and_feedback"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS sop_documents (
            id          SERIAL PRIMARY KEY,
            doc_title   VARCHAR(255) NOT NULL,
            section_ref VARCHAR(128),
            zone        VARCHAR(64),
            hazard_tag  VARCHAR(64),
            content     TEXT NOT NULL,
            embedding   vector(768),
            created_at  TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at  TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_sop_documents_embedding
            ON sop_documents USING hnsw (embedding vector_cosine_ops)
            WITH (m = 16, ef_construction = 64)
            WHERE embedding IS NOT NULL;
        """
    )

    op.add_column(
        "alerts",
        sa.Column("false_positive", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "alerts",
        sa.Column("feedback_notes", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("alerts", "feedback_notes")
    op.drop_column("alerts", "false_positive")
    op.execute("DROP INDEX IF EXISTS idx_sop_documents_embedding;")
    op.execute("DROP TABLE IF EXISTS sop_documents;")
