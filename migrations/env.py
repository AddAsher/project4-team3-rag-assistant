"""Alembic setup. Uses DATABASE_URL from the settings, like the app."""

from alembic import context

from app.core.config import load_settings
from app.core.database import Database
from app.core.logging import configure_logging
from app.models import Base


def run_migrations() -> None:
    if context.is_offline_mode():
        raise SystemExit("Offline mode (--sql) is not set up. Run against a database.")
    settings = load_settings()
    configure_logging(settings, service="p4-rag-migrate")
    database = Database(settings)
    try:
        with database.engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        database.close()


run_migrations()
