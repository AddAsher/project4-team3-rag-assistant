"""Shared fixtures: test settings, signing keys and tokens shaped like P3's."""

import json
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.database import Database
from app.domain.types import AuditEvent, Principal, Role
from app.main import create_app

KID = "test-key"
USER_ID = "7d0f3f0e-6f0a-4c39-9a55-0d6d1a0c9b11"
OTHER_USER_ID = "b0a1c2d3-1111-4222-8333-444455556666"

TokenFactory = Callable[..., str]


def new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks_for(key: rsa.RSAPrivateKey, kid: str = KID) -> dict[str, Any]:
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": kid, "use": "sig", "alg": "RS256"}]}


def p3_claims(**changes: Any) -> dict[str, Any]:
    """P3's claims. Pass a claim to change it, or None to leave it out."""
    now = int(time.time())
    claims = {
        "iss": "lms-identity",
        "aud": ["lms-api"],
        "sub": USER_ID,
        "roles": ["LEARNER"],
        "status": "ACTIVE",
        "iat": now,
        "exp": now + 900,
        "jti": str(uuid.uuid4()),
        "sid": str(uuid.uuid4()),
        **changes,
    }
    return {name: value for name, value in claims.items() if value is not None}


@pytest.fixture(scope="session")
def signing_key() -> rsa.RSAPrivateKey:
    return new_key()


@pytest.fixture(scope="session")
def make_token(signing_key: rsa.RSAPrivateKey) -> TokenFactory:
    def make(key: Any = signing_key, kid: str | None = KID, **changes: Any) -> str:
        headers = {} if kid is None else {"kid": kid}
        return jwt.encode(p3_claims(**changes), key, algorithm="RS256", headers=headers)

    return make


@pytest.fixture(scope="session")
def jwks_file(signing_key: rsa.RSAPrivateKey, tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("keys") / "jwks.json"
    path.write_text(json.dumps(jwks_for(signing_key)))
    return path


@pytest.fixture
def settings(jwks_file: Path, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        # Nothing listens here: unit tests must not need a database.
        database_url="postgresql+psycopg://nobody:nothing@127.0.0.1:1/none",
        jwks_file=jwks_file,
        storage_dir=tmp_path / "storage",
        cors_allowed_origins="http://localhost:5173",
    )


@pytest.fixture
def offline_database(settings: Settings) -> Iterator[Database]:
    """For building components in tests that need no Postgres. It never connects by itself."""
    database = Database(settings)
    yield database
    database.close()


@pytest.fixture
def learner() -> Principal:
    return Principal(uuid.UUID(USER_ID), frozenset({Role.LEARNER}), access_token="x")


class RecordingAuditLog:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def record(self, events: list[AuditEvent]) -> None:
        self.events.extend(events)


@pytest.fixture
def audit_log() -> RecordingAuditLog:
    return RecordingAuditLog()


@pytest.fixture
def app(settings: Settings, audit_log: RecordingAuditLog) -> FastAPI:
    app = create_app(settings)
    # The real one needs a database.
    app.state.audit_log = audit_log
    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


@pytest.fixture
def auth(make_token: TokenFactory) -> Callable[..., dict[str, str]]:
    """Request headers for a role: auth("ADMIN")."""

    def headers(role: str, **claims: Any) -> dict[str, str]:
        return {"Authorization": f"Bearer {make_token(roles=[role], **claims)}"}

    return headers
