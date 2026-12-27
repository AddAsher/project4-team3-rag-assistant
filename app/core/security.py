"""P3 token validation and role checks.

The user's id and roles come only from a verified token, never from the request body or query.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings
from app.core.errors import (
    ForbiddenError,
    InvalidTokenError,
    ServiceUnavailableError,
    UnauthorizedError,
)
from app.domain.types import Principal, Role

ALGORITHM = "RS256"
CLOCK_SKEW_SECONDS = 60
JWKS_TTL_SECONDS = 300
JWKS_TIMEOUT_SECONDS = 3
# Anyone can send a token with a made-up kid, so those must not each cause a call to P3.
UNKNOWN_KID_REFETCH_SECONDS = 30
# While P3 is down, answer 503 at once instead of making every request wait for a timeout.
FAILED_FETCH_RETRY_SECONDS = 5

logger = logging.getLogger(__name__)


class JwksCache:
    """P3's public signing keys by kid."""

    def __init__(
        self, fetch: Callable[[], Any], clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._fetch = fetch
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: dict[str, RSAPublicKey] = {}
        self._expires_at = float("-inf")
        self._last_failure = float("-inf")
        self._last_unknown_kid_refetch = float("-inf")

    def key_for(self, kid: str) -> RSAPublicKey | None:
        """The key, or None if P3 has no such key. Raises ServiceUnavailableError if P3 is down."""
        with self._lock:
            if self._clock() >= self._expires_at:
                self._refresh()
            elif kid not in self._keys and self._may_refetch_for_unknown_kid():
                self._last_unknown_kid_refetch = self._clock()
                self._refresh()
            return self._keys.get(kid)

    def _may_refetch_for_unknown_kid(self) -> bool:
        if self._last_failure > float("-inf"):
            return True  # the last fetch failed, so _refresh decides between a retry and a 503
        return self._clock() - self._last_unknown_kid_refetch >= UNKNOWN_KID_REFETCH_SECONDS

    def _refresh(self) -> None:
        if self._clock() - self._last_failure < FAILED_FETCH_RETRY_SECONDS:
            raise ServiceUnavailableError()
        try:
            keys = _parse_jwks(self._fetch())
        except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError) as exc:
            self._last_failure = self._clock()
            logger.warning("The token signing keys are not available: %s", type(exc).__name__)
            raise ServiceUnavailableError() from exc
        self._keys = keys
        self._expires_at = self._clock() + JWKS_TTL_SECONDS
        self._last_failure = float("-inf")


def _parse_jwks(document: Any) -> dict[str, RSAPublicKey]:
    entries = document.get("keys") if isinstance(document, dict) else None
    if not isinstance(entries, list):
        raise ValueError("not a JWKS document")
    keys: dict[str, RSAPublicKey] = {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("kty") != "RSA":
            continue
        if entry.get("use", "sig") != "sig" or not isinstance(entry.get("kid"), str):
            continue
        try:
            key = jwt.algorithms.RSAAlgorithm.from_jwk(entry)
        except jwt.InvalidKeyError:
            continue
        if isinstance(key, RSAPublicKey):
            keys[entry["kid"]] = key
    if not keys:
        raise ValueError("the JWKS document has no usable RSA key")
    return keys


class TokenVerifier:
    def __init__(self, keys: JwksCache, issuer: str, audience: str) -> None:
        self._keys = keys
        self._issuer = issuer
        self._audience = audience

    def verify(self, token: str) -> Principal:
        """Raises InvalidTokenError, or ServiceUnavailableError when the keys can't be fetched."""
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if header.get("alg") != ALGORITHM or not isinstance(kid, str):
                raise InvalidTokenError()
            key = self._keys.key_for(kid)
            if key is None:
                raise InvalidTokenError()
            claims = jwt.decode(
                token,
                key,
                # Pinned: the token's own header must never choose the algorithm.
                algorithms=[ALGORITHM],
                issuer=self._issuer,
                audience=self._audience,
                leeway=CLOCK_SKEW_SECONDS,
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
            user_id = UUID(claims["sub"])
        except (jwt.InvalidTokenError, ValueError) as exc:
            raise InvalidTokenError() from exc
        return Principal(user_id, _known_roles(claims.get("roles")), access_token=token)


def _known_roles(claim: object) -> frozenset[Role]:
    """Roles P4 doesn't know are dropped, so they grant nothing."""
    if not isinstance(claim, list):
        return frozenset()
    return frozenset(role for role in Role if role.value in claim)


def build_token_verifier(settings: Settings) -> TokenVerifier:
    def from_file(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def from_url() -> Any:
        response = httpx.get(settings.jwks_url, timeout=JWKS_TIMEOUT_SECONDS)
        return response.raise_for_status().json()

    jwks_file = settings.jwks_file
    fetch = from_url if jwks_file is None else partial(from_file, jwks_file)
    return TokenVerifier(JwksCache(fetch), settings.jwt_issuer, settings.jwt_audience)


_bearer = HTTPBearer(
    auto_error=False,
    bearerFormat="JWT",
    description="A P3 access token. For local work: `python scripts/dev_token.py --role LEARNER`",
)


def get_current_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None:
        raise UnauthorizedError()
    verifier: TokenVerifier = request.app.state.token_verifier
    principal = verifier.verify(credentials.credentials)
    request.state.principal = principal  # for the audit log
    return principal


def require_roles(*allowed: Role) -> Callable[[Principal], Principal]:
    """A dependency that lets a user through if they have at least one of these roles."""

    def check(principal: Annotated[Principal, Depends(get_current_principal)]) -> Principal:
        if principal.roles.isdisjoint(allowed):
            raise ForbiddenError()
        return principal

    return check
