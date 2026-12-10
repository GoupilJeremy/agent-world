"""
Épic 6 - Collaboration: project_members table (US-041)

Revision ID: 20260826_0006
Revises: 20260826_0005
Create Date: 2026-08-26

Tables created:
  - project_members: per-project user membership with project role
"""

import sqlalchemy as sa
from alembic import op

revision = "20260826_0006"
down_revision = "20260826_0005"
branch_labels = None
depends_on = None


_inspector = None


def _get_inspector():
    global _inspector
    if _inspector is None:
        _inspector = sa.inspect(op.get_bind())
    return _inspector


def upgrade() -> None:
    """Upgrade database schema with project_members table."""
    if _get_inspector().has_table("project_members"):
        return
    op.create_table(
        "project_members",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=50), nullable=False, default="member"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    )
    op.create_index(
        "ix_project_members_project_id",
        "project_members",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        "ix_project_members_user_id",
        "project_members",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    """Remove project_members table."""
    if not _get_inspector().has_table("project_members"):
        return
    op.drop_index("ix_project_members_user_id", table_name="project_members")
    op.drop_index("ix_project_members_project_id", table_name="project_members")
    op.drop_table("project_members")
