"""findings: agent_id, last_seen_at, occurrence_count for de-duplication

Revision ID: c3d91f2a7b10
Revises: a7035d6d41c6
Create Date: 2026-12-03 10:00:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c3d91f2a7b10"
down_revision: str | None = "a7035d6d41c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("findings", sa.Column("agent_id", sa.String(length=36), nullable=True))
    op.add_column(
        "findings",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.add_column(
        "findings", sa.Column("occurrence_count", sa.Integer(), server_default="1", nullable=False)
    )
    op.execute(
        "UPDATE findings SET agent_id = agent_runs.agent_id, last_seen_at = findings.created_at "
        "FROM agent_runs WHERE findings.agent_run_id = agent_runs.id"
    )
    op.alter_column("findings", "agent_id", nullable=False)
    op.create_foreign_key(
        "findings_agent_id_fkey", "findings", "agents", ["agent_id"], ["id"], ondelete="CASCADE"
    )
    op.create_index("ix_findings_agent_id_status", "findings", ["agent_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_findings_agent_id_status", table_name="findings")
    op.drop_constraint("findings_agent_id_fkey", "findings", type_="foreignkey")
    op.drop_column("findings", "occurrence_count")
    op.drop_column("findings", "last_seen_at")
    op.drop_column("findings", "agent_id")
