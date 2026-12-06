from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import get_settings

settings = get_settings()

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    connect_args=connect_args,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


# Columns added after the first release. create_all() never alters existing tables, so
# databases created by an older version get these added on startup. (Alembic is the
# long-term answer; this keeps existing Docker volumes working in the meantime.)
TASK_COLUMN_UPGRADES = {
    "priority": "VARCHAR(10) NOT NULL DEFAULT 'medium'",
    "due_date": "DATE NULL",
    "tags": "JSON NULL",
    "completed_at": "DATETIME NULL",
}


def ensure_schema(eng=None) -> list[str]:
    """Add any missing task columns. Returns the names of the columns that were added."""
    eng = eng or engine
    inspector = inspect(eng)
    if "tasks" not in inspector.get_table_names():
        return []
    existing = {c["name"] for c in inspector.get_columns("tasks")}
    added = []
    with eng.begin() as conn:
        for column, ddl in TASK_COLUMN_UPGRADES.items():
            if column not in existing:
                conn.execute(text(f"ALTER TABLE tasks ADD COLUMN {column} {ddl}"))
                added.append(column)
    return added


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
