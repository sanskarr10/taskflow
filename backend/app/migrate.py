from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from .database import engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
LOCK_NAME = "taskflow_migrations"


def alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return cfg


def run_migrations(eng=None, revision: str = "head") -> None:
    """Upgrade the schema. On MySQL a named lock makes concurrent replicas queue up instead of racing."""
    eng = eng or engine
    cfg = alembic_config()
    cfg.attributes["engine"] = eng
    with eng.connect() as lock_conn:
        is_mysql = eng.dialect.name == "mysql"
        if is_mysql and lock_conn.execute(text("SELECT GET_LOCK(:n, 120)"), {"n": LOCK_NAME}).scalar() != 1:
            raise RuntimeError("Timed out waiting for another instance to finish running migrations")
        try:
            command.upgrade(cfg, revision)
        finally:
            if is_mysql:
                lock_conn.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": LOCK_NAME})


def downgrade_migrations(eng, revision: str) -> None:
    cfg = alembic_config()
    cfg.attributes["engine"] = eng
    command.downgrade(cfg, revision)
