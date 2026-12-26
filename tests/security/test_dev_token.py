from pathlib import Path

import jwt
import pytest

from app.core.config import Settings
from app.core.security import build_token_verifier
from scripts.dev_token import ROLES, create_token


@pytest.mark.parametrize("role", ROLES)
def test_dev_token_is_accepted(settings: Settings, tmp_path: Path, role: str) -> None:
    token = create_token(role, tmp_path)
    verifier = build_token_verifier(
        settings.model_copy(update={"jwks_file": tmp_path / "jwks.json"})
    )
    principal = verifier.verify(token)
    assert principal.roles == {role}

    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] == 3600
    assert {"sub", "roles", "status", "iat", "exp", "jti", "sid", "iss", "aud"} == set(claims)


def test_key_is_reused(tmp_path: Path) -> None:
    create_token("LEARNER", tmp_path)
    before = (tmp_path / "private.pem").read_bytes()
    create_token("ADMIN", tmp_path)
    assert (tmp_path / "private.pem").read_bytes() == before
    assert "PRIVATE" not in (tmp_path / "jwks.json").read_text()
