"""Which tokens are accepted, through a real HTTP request."""

import base64
import json
import time
from pathlib import Path
from typing import Annotated, Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core import security
from app.core.config import Settings
from app.core.errors import ServiceUnavailableError, register_error_handlers
from app.core.security import (
    JwksCache,
    TokenVerifier,
    build_token_verifier,
    get_current_principal,
    require_roles,
)
from app.domain.types import Principal, Role
from tests.conftest import KID, USER_ID, TokenFactory, jwks_for, new_key, p3_claims


class FakeJwks:
    """Stands in for P3's JWKS endpoint, and counts the calls."""

    def __init__(self, document: Any) -> None:
        self.document = document
        self.down = False
        self.calls = 0

    def __call__(self) -> Any:
        self.calls += 1
        if self.down:
            raise httpx.ConnectError("refused")
        return self.document


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def jwks(signing_key: rsa.RSAPrivateKey) -> FakeJwks:
    return FakeJwks(jwks_for(signing_key))


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def client(jwks: FakeJwks, clock: Clock) -> TestClient:
    app = FastAPI()
    register_error_handlers(app)
    app.state.token_verifier = TokenVerifier(JwksCache(jwks, clock), "lms-identity", "lms-api")

    @app.get("/me")
    def me(principal: Annotated[Principal, Depends(get_current_principal)]) -> dict[str, Any]:
        return {"user_id": str(principal.user_id), "roles": sorted(principal.roles)}

    @app.get("/admin")
    def admin(principal: Annotated[Principal, Depends(require_roles(Role.ADMIN))]) -> str:
        return "ok"

    return TestClient(app)


def call(client: TestClient, token: str, path: str = "/me") -> httpx.Response:
    return client.get(path, headers={"Authorization": f"Bearer {token}"})


def assert_invalid(response: httpx.Response) -> None:
    assert response.status_code == 401
    assert response.json()["code"] == "INVALID_TOKEN"
    assert response.headers["WWW-Authenticate"].startswith("Bearer")


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@pytest.mark.parametrize("role", ["LEARNER", "TRAINER", "ADMIN"])
def test_valid_token(client: TestClient, make_token: TokenFactory, role: str) -> None:
    response = call(client, make_token(roles=[role]))
    assert response.status_code == 200
    assert response.json() == {"user_id": USER_ID, "roles": [role]}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Basic dXNlcjpwdw=="}])
def test_missing_token(client: TestClient, headers: dict[str, str]) -> None:
    response = client.get("/me", headers=headers)
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("token", ["not-a-token", "a.b.c", "e30.e30.e30"])
def test_malformed(client: TestClient, token: str) -> None:
    assert_invalid(call(client, token))


def test_expired_and_clock_skew(client: TestClient, make_token: TokenFactory) -> None:
    now = int(time.time())
    assert_invalid(call(client, make_token(iat=now - 1000, exp=now - 90)))
    assert call(client, make_token(iat=now - 1000, exp=now - 30)).status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"iss": "someone-else"},
        {"aud": ["other-api"]},
        {"iat": int(time.time()) + 3600},
        {"sub": "not-a-uuid"},
        {"sub": None},
        {"exp": None},
        {"iat": None},
        {"iss": None},
        {"aud": None},
    ],
    ids=lambda changes: "-".join(f"{k}={str(v)[:12]}" for k, v in changes.items()),
)
def test_wrong_or_missing_claim(
    client: TestClient, make_token: TokenFactory, changes: dict[str, Any]
) -> None:
    assert_invalid(call(client, make_token(**changes)))


def test_wrong_key(client: TestClient, make_token: TokenFactory) -> None:
    assert_invalid(call(client, make_token(key=new_key())))


def test_alg_none(client: TestClient) -> None:
    token = jwt.encode(p3_claims(roles=["ADMIN"]), None, algorithm="none", headers={"kid": KID})
    assert_invalid(call(client, token))


def test_hs256_signed_with_the_public_key(
    client: TestClient, signing_key: rsa.RSAPrivateKey
) -> None:
    """The classic attack: the public key is public, so anyone could use it as an HMAC secret."""
    public_pem = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    header = b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": KID}).encode())
    payload = b64(json.dumps(p3_claims(roles=["ADMIN"])).encode())
    mac = hmac.HMAC(public_pem, hashes.SHA256())
    mac.update(f"{header}.{payload}".encode())
    assert_invalid(call(client, f"{header}.{payload}.{b64(mac.finalize())}"))


def test_missing_kid(client: TestClient, make_token: TokenFactory) -> None:
    assert_invalid(call(client, make_token(kid=None)))


def test_keys_are_cached_for_five_minutes(
    client: TestClient, make_token: TokenFactory, jwks: FakeJwks, clock: Clock
) -> None:
    call(client, make_token())
    clock.now += 299
    call(client, make_token())
    assert jwks.calls == 1
    clock.now += 2
    call(client, make_token())
    assert jwks.calls == 2


def test_unknown_kid_triggers_a_refetch(
    client: TestClient, make_token: TokenFactory, jwks: FakeJwks
) -> None:
    assert call(client, make_token()).status_code == 200
    rotated = new_key()
    jwks.document = jwks_for(rotated, kid="new-key")
    assert call(client, make_token(key=rotated, kid="new-key")).status_code == 200
    assert jwks.calls == 2


def test_unknown_kid_refetches_are_limited(
    client: TestClient, make_token: TokenFactory, jwks: FakeJwks, clock: Clock
) -> None:
    call(client, make_token())
    for number in range(10):
        assert_invalid(call(client, make_token(kid=f"made-up-{number}")))
    assert jwks.calls == 2
    clock.now += security.UNKNOWN_KID_REFETCH_SECONDS + 1
    assert_invalid(call(client, make_token(kid="made-up")))
    assert jwks.calls == 3


@pytest.mark.parametrize("document", [None, {}, {"keys": "x"}, {"keys": []}, []])
def test_jwks_down_or_useless_gives_503(
    client: TestClient, make_token: TokenFactory, jwks: FakeJwks, document: Any
) -> None:
    jwks.document = document
    jwks.down = document is None
    response = call(client, make_token())
    assert response.status_code == 503
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"


def test_recovers_after_jwks_was_down(
    client: TestClient, make_token: TokenFactory, jwks: FakeJwks, clock: Clock
) -> None:
    jwks.down = True
    assert call(client, make_token()).status_code == 503
    jwks.down = False
    clock.now += 60
    assert call(client, make_token()).status_code == 200


def test_jwks_down_while_checking_an_unknown_kid_gives_503(
    client: TestClient, make_token: TokenFactory, jwks: FakeJwks
) -> None:
    call(client, make_token())
    jwks.down = True
    # The key may be a new one from P3, so "invalid token" would be a guess. Known keys still work.
    assert call(client, make_token(kid="maybe-new")).status_code == 503
    assert call(client, make_token(kid="maybe-new")).status_code == 503
    assert call(client, make_token()).status_code == 200


def test_wrong_role(client: TestClient, make_token: TokenFactory) -> None:
    assert call(client, make_token(roles=["ADMIN"]), "/admin").status_code == 200
    response = call(client, make_token(roles=["LEARNER", "TRAINER"]), "/admin")
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


@pytest.mark.parametrize("roles", [None, [], ["SUPERUSER"], ["admin"], "ADMIN", [1, None]])
def test_unknown_roles_grant_nothing(
    client: TestClient, make_token: TokenFactory, roles: Any
) -> None:
    token = make_token(roles=roles)
    assert call(client, token).json()["roles"] == []
    assert call(client, token, "/admin").status_code == 403


def test_token_is_not_in_repr(settings: Settings, make_token: TokenFactory) -> None:
    token = make_token()
    principal = build_token_verifier(settings).verify(token)
    assert principal.access_token == token
    assert token not in repr(principal)


def test_missing_jwks_file_gives_503(
    settings: Settings, make_token: TokenFactory, tmp_path: Path
) -> None:
    missing = settings.model_copy(update={"jwks_file": tmp_path / "none.json"})
    with pytest.raises(ServiceUnavailableError):
        build_token_verifier(missing).verify(make_token())


def test_keys_are_fetched_from_jwks_url(
    settings: Settings,
    make_token: TokenFactory,
    jwks: FakeJwks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_get(url: str, **_: Any) -> httpx.Response:
        assert url == settings.jwks_url
        return httpx.Response(200, json=jwks.document, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    verifier = build_token_verifier(settings.model_copy(update={"jwks_file": None}))
    assert str(verifier.verify(make_token()).user_id) == USER_ID


def test_jwks_file_in_production_fails_at_startup(jwks_file: Path) -> None:
    with pytest.raises(ValidationError, match="JWKS_FILE"):
        Settings(
            _env_file=None,
            app_env="production",
            database_url="postgresql+psycopg://a:b@c/d",
            jwks_file=jwks_file,
        )
