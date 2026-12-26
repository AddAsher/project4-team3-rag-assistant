"""Database engine and the session that routes and services use."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings

CONNECT_TIMEOUT_SECONDS = 3


class Database:
    """Connects on first use, so the app also starts while Postgres is down."""

    def __init__(self, settings: Settings) -> None:
        self.engine = create_engine(
            settings.database_url.get_secret_value(),
            pool_pre_ping=True,
            pool_timeout=10,
            connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
            # Keep SQL values (questions, document text) out of error messages.
            hide_parameters=True,
        )
        self.new_session = sessionmaker(self.engine, expire_on_commit=False)

    def check(self) -> None:
        """Raises a SQLAlchemy error when Postgres can't be reached."""
        with self.engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def close(self) -> None:
        self.engine.dispose()


def get_database(request: Request) -> Database:
    database: Database = request.app.state.database
    return database


def get_session(database: Annotated[Database, Depends(get_database)]) -> Iterator[Session]:
    """One session per request. Call session.commit() yourself; anything else is rolled back."""
    with database.new_session() as session:
        yield session
