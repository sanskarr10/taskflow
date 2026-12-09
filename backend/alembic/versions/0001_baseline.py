"""Baseline: users and tasks as shipped in v1.0 / v1.1.

Safe to run on three kinds of database:
  * empty                      -> creates both tables
  * created by v1.0            -> adds the columns v1.1 introduced
  * created by v1.1            -> nothing to do
so existing installs adopt Alembic without losing data.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

V11_TASK_COLUMNS = {
    "priority": lambda: sa.Column("priority", sa.String(10), nullable=False, server_default="medium"),
    "due_date": lambda: sa.Column("due_date", sa.Date(), nullable=True),
    "tags": lambda: sa.Column("tags", sa.JSON(), nullable=True),
    "completed_at": lambda: sa.Column("completed_at", sa.DateTime(), nullable=True),
}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())

    if "users" not in tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(255), nullable=False),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)

    if "tasks" not in tables:
        op.create_table(
            "tasks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("status", sa.Enum("todo", "in_progress", "done", name="taskstatus"), nullable=False),
            sa.Column("priority", sa.String(10), nullable=False, server_default="medium"),
            sa.Column("due_date", sa.Date(), nullable=True),
            sa.Column("tags", sa.JSON(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        )
        op.create_index("ix_tasks_owner_id", "tasks", ["owner_id"])
    else:
        existing = {c["name"] for c in inspector.get_columns("tasks")}
        for name, make_column in V11_TASK_COLUMNS.items():
            if name not in existing:
                op.add_column("tasks", make_column())


def downgrade() -> None:
    op.drop_table("tasks")
    op.drop_table("users")
