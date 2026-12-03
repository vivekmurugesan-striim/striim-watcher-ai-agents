"""findings.kind (alert/insight) and finding_questions for follow-ups

Revision ID: d5e8a1c4f203
Revises: c3d91f2a7b10
Create Date: 2026-12-03 13:00:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d5e8a1c4f203"
down_revision: str | None = "c3d91f2a7b10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "findings", sa.Column("kind", sa.String(length=20), server_default="alert", nullable=False)
    )
    op.create_table(
        "finding_questions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("finding_id", sa.String(length=36), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("cost_estimate_usd", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["finding_id"], ["findings.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_finding_questions_finding_id", "finding_questions", ["finding_id", "created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_finding_questions_finding_id", table_name="finding_questions")
    op.drop_table("finding_questions")
    op.drop_column("findings", "kind")
