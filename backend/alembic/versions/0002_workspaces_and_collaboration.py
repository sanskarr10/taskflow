"""Workspaces, roles, assignees, comments, audit log and account security.

Existing data is preserved: every existing user gets a personal workspace (as its owner) and all of
that user's tasks move into it.

Revision ID: 0002
Revises: 0001
"""

from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def upgrade() -> None:
    # --- users: display name, session revocation, lockout
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("name", sa.String(100), nullable=True))
        batch.add_column(sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("failed_login_count", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("locked_until", sa.DateTime(), nullable=True))

    # --- workspaces and memberships
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "memberships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_membership_workspace_user"),
    )
    op.create_index("ix_memberships_workspace_id", "memberships", ["workspace_id"])
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])

    # --- tasks: workspace (filled in below), assignee, version
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("workspace_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("assignee_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))

    # --- backfill: one personal workspace per existing user
    bind = op.get_bind()
    meta = sa.MetaData()
    users = sa.Table("users", meta, sa.Column("id", sa.Integer, primary_key=True), sa.Column("email", sa.String))
    workspaces = sa.Table(
        "workspaces",
        meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String),
        sa.Column("created_by_id", sa.Integer),
        sa.Column("created_at", sa.DateTime),
    )
    memberships = sa.Table(
        "memberships",
        meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workspace_id", sa.Integer),
        sa.Column("user_id", sa.Integer),
        sa.Column("role", sa.String),
        sa.Column("created_at", sa.DateTime),
    )
    tasks = sa.Table(
        "tasks",
        meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("owner_id", sa.Integer),
        sa.Column("workspace_id", sa.Integer),
    )
    for user_id, email in bind.execute(sa.select(users.c.id, users.c.email)).all():
        result = bind.execute(
            sa.insert(workspaces).values(
                name=f"{email.split('@')[0]}'s workspace"[:80], created_by_id=user_id, created_at=_now()
            )
        )
        workspace_id = result.inserted_primary_key[0]
        bind.execute(
            sa.insert(memberships).values(workspace_id=workspace_id, user_id=user_id, role="owner", created_at=_now())
        )
        bind.execute(sa.update(tasks).where(tasks.c.owner_id == user_id).values(workspace_id=workspace_id))

    # --- tasks: enforce the new constraints now that every row has a workspace
    with op.batch_alter_table("tasks") as batch:
        batch.alter_column("workspace_id", existing_type=sa.Integer(), nullable=False)
        batch.create_index("ix_tasks_workspace_status", ["workspace_id", "status"])
        batch.create_foreign_key("fk_tasks_workspace_id", "workspaces", ["workspace_id"], ["id"], ondelete="CASCADE")
        batch.create_foreign_key("fk_tasks_assignee_id", "users", ["assignee_id"], ["id"], ondelete="SET NULL")

    # --- comments and audit trail
    op.create_table(
        "comments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_comments_task_id", "comments", ["task_id"])
    op.create_table(
        "activities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_activities_workspace_id", "activities", ["workspace_id"])
    op.create_index("ix_activities_task_id", "activities", ["task_id"])


def downgrade() -> None:
    # Workspace membership, comments and the audit trail are discarded; tasks and users are kept.
    op.drop_table("activities")
    op.drop_table("comments")
    with op.batch_alter_table("tasks") as batch:
        batch.drop_constraint("fk_tasks_assignee_id", type_="foreignkey")
        batch.drop_constraint("fk_tasks_workspace_id", type_="foreignkey")
        batch.drop_index("ix_tasks_workspace_status")
        batch.drop_column("version")
        batch.drop_column("assignee_id")
        batch.drop_column("workspace_id")
    op.drop_table("memberships")
    op.drop_table("workspaces")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("locked_until")
        batch.drop_column("failed_login_count")
        batch.drop_column("token_version")
        batch.drop_column("name")
