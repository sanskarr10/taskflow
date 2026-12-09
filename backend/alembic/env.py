from alembic import context

from app import models  # noqa: F401  (registers the tables on Base.metadata)
from app.database import Base
from app.database import engine as app_engine

target_metadata = Base.metadata


def run_migrations_online() -> None:
    # app.migrate.run_migrations() hands in an engine; the CLI (`alembic upgrade head`) uses the app's own.
    connectable = context.config.attributes.get("engine") or app_engine
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("Offline migrations are not supported; run against a live database.")
run_migrations_online()
