"""Alembic migrations: fresh installs, upgrades of existing data, and agreement with the ORM models."""

import pytest
from sqlalchemy import create_engine, inspect, text

from app.database import Base
from app.migrate import downgrade_migrations, run_migrations


def sqlite_engine(tmp_path, name="db.sqlite"):
    return create_engine(f"sqlite:///{tmp_path / name}")


def create_v10_database(eng):
    """The schema exactly as v1.0 shipped it: no priority / due_date / tags, no workspaces."""
    with eng.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(255) NOT NULL, "
                "password_hash VARCHAR(255) NOT NULL, created_at DATETIME NOT NULL)"
            )
        )
        conn.execute(text("CREATE UNIQUE INDEX ix_users_email ON users (email)"))
        conn.execute(
            text(
                "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title VARCHAR(200) NOT NULL, description TEXT, "
                "status VARCHAR(11) NOT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL, "
                "owner_id INTEGER NOT NULL REFERENCES users (id))"
            )
        )
        conn.execute(text("INSERT INTO users VALUES (1, 'old@example.com', 'hash', '2026-01-01 00:00:00')"))
        conn.execute(text("INSERT INTO users VALUES (2, 'second@example.com', 'hash', '2026-01-02 00:00:00')"))
        for task_id, title, owner in [(1, "first", 1), (2, "second", 1), (3, "theirs", 2)]:
            conn.execute(
                text(
                    "INSERT INTO tasks (id, title, status, created_at, updated_at, owner_id) "
                    "VALUES (:i, :t, 'todo', '2026-01-03 00:00:00', '2026-01-03 00:00:00', :o)"
                ),
                {"i": task_id, "t": title, "o": owner},
            )


def columns(eng, table):
    return {c["name"] for c in inspect(eng).get_columns(table)}


def test_fresh_database_matches_the_models(tmp_path):
    eng = sqlite_engine(tmp_path)
    run_migrations(eng)
    inspector = inspect(eng)
    model_tables = set(Base.metadata.tables)
    assert model_tables <= set(inspector.get_table_names())
    for name, table in Base.metadata.tables.items():
        assert columns(eng, name) == {c.name for c in table.columns}, f"columns differ for {name}"
        # Every foreign key declared on the models exists in the migrated schema.
        declared = {(fk.parent.name, fk.column.table.name) for fk in table.foreign_keys}
        migrated = {
            (c, fk["referred_table"]) for fk in inspector.get_foreign_keys(name) for c in fk["constrained_columns"]
        }
        assert declared == migrated, f"foreign keys differ for {name}"


def test_upgrading_a_v10_database_keeps_data_and_creates_workspaces(tmp_path):
    eng = sqlite_engine(tmp_path)
    create_v10_database(eng)
    run_migrations(eng)

    with eng.connect() as conn:
        tasks = conn.execute(
            text("SELECT id, title, priority, tags, workspace_id, version FROM tasks ORDER BY id")
        ).all()
        assert [t.title for t in tasks] == ["first", "second", "theirs"]
        assert {t.priority for t in tasks} == {"medium"}  # column added with its default
        assert all(t.version == 1 for t in tasks)

        # Each existing user got a personal workspace, and their tasks moved into it.
        spaces = conn.execute(
            text(
                "SELECT m.user_id, m.role, w.id, w.name FROM memberships m JOIN workspaces w ON w.id = m.workspace_id "
                "ORDER BY m.user_id"
            )
        ).all()
        assert [(s.user_id, s.role, s.name) for s in spaces] == [
            (1, "owner", "old's workspace"),
            (2, "owner", "second's workspace"),
        ]
        by_user = {s.user_id: s.id for s in spaces}
        assert [t.workspace_id for t in tasks] == [by_user[1], by_user[1], by_user[2]]
        assert conn.execute(text("SELECT token_version, failed_login_count FROM users")).all() == [(0, 0), (0, 0)]


def test_migrations_are_idempotent_and_resumable(tmp_path):
    eng = sqlite_engine(tmp_path)
    run_migrations(eng)
    run_migrations(eng)  # nothing to do the second time
    with eng.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0002"


def test_baseline_adopts_a_v11_database(tmp_path):
    """A database created by v1.1's create_all() has the v1.1 columns but no alembic_version table."""
    eng = sqlite_engine(tmp_path)
    create_v10_database(eng)
    with eng.begin() as conn:
        conn.execute(text("ALTER TABLE tasks ADD COLUMN priority VARCHAR(10) NOT NULL DEFAULT 'high'"))
        conn.execute(text("ALTER TABLE tasks ADD COLUMN due_date DATE"))
        conn.execute(text("ALTER TABLE tasks ADD COLUMN tags JSON"))
        conn.execute(text("ALTER TABLE tasks ADD COLUMN completed_at DATETIME"))
    run_migrations(eng)
    with eng.connect() as conn:
        assert conn.execute(text("SELECT DISTINCT priority FROM tasks")).scalars().all() == ["high"]  # untouched


def test_downgrade_removes_collaboration_tables_but_keeps_tasks(tmp_path):
    eng = sqlite_engine(tmp_path)
    create_v10_database(eng)
    run_migrations(eng)
    downgrade_migrations(eng, "0001")
    inspector = inspect(eng)
    assert {"workspaces", "memberships", "comments", "activities"}.isdisjoint(inspector.get_table_names())
    assert "workspace_id" not in columns(eng, "tasks") and "token_version" not in columns(eng, "users")
    with eng.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM tasks")).scalar() == 3
    run_migrations(eng)  # and it can go forward again
    assert "workspaces" in inspect(eng).get_table_names()


@pytest.mark.parametrize("bad", ["not-a-revision"])
def test_unknown_revision_is_an_error(tmp_path, bad):
    with pytest.raises(Exception):  # noqa: B017
        run_migrations(sqlite_engine(tmp_path), revision=bad)
