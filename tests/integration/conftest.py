"""A real Postgres for the tests that need one. Uses its own database, never your local data."""

import os
from collections.abc import Iterator

import pytest
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.database import Database


@pytest.fixture(scope="module")
def database_url() -> Iterator[str]:
    """Creates `<your database>_test` next to the one in DATABASE_URL, and removes it after."""
    try:
        base = make_url(Settings().database_url.get_secret_value())
    except ValidationError:
        pytest.fail("Set DATABASE_URL, or copy .env.example to .env")
    test_url = base.set(database=f"{base.database}_test")
    admin = create_engine(base, isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 3})
    try:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{test_url.database}" WITH (FORCE)'))
            connection.execute(text(f'CREATE DATABASE "{test_url.database}"'))
    except OperationalError:
        pytest.fail(
            "Can't connect with DATABASE_URL. Is Postgres running (docker compose up -d --wait db) "
            "and is the password the one it was first started with?"
        )
    url = test_url.render_as_string(hide_password=False)
    # migrations/env.py reads the address from the environment.
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    yield url
    if previous is None:
        del os.environ["DATABASE_URL"]
    else:
        os.environ["DATABASE_URL"] = previous
    with admin.connect() as connection:
        connection.execute(text(f'DROP DATABASE "{test_url.database}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture(scope="module")
def database(database_url: str) -> Iterator[Database]:
    database = Database(Settings(_env_file=None, database_url=database_url))
    yield database
    database.close()


@pytest.fixture(scope="module")
def alembic_config() -> Config:
    return Config("alembic.ini")
