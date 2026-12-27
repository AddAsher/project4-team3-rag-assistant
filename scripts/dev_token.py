"""Print a token shaped like P3's, so you can call the API without running P3.

    python scripts/dev_token.py --role LEARNER

The first run creates a key pair in secrets/dev/ (never committed). The API trusts it when
JWKS_FILE=secrets/dev/jwks.json, which is only allowed when APP_ENV is local or test.
"""

import argparse
import json
import os
import time
import uuid
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

KEY_DIR = Path(__file__).resolve().parent.parent / "secrets" / "dev"
KID = "p4-local-dev"
ISSUER = "lms-identity"
AUDIENCE = "lms-api"
LIFETIME_SECONDS = 3600
ROLES = ("LEARNER", "TRAINER", "ADMIN")


def _write_private(path: Path, data: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as file:
        file.write(data)


def load_or_create_key(key_dir: Path) -> rsa.RSAPrivateKey:
    private_path = key_dir / "private.pem"
    if private_path.exists():
        key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
        if not isinstance(key, rsa.RSAPrivateKey):
            raise SystemExit(f"{private_path} is not an RSA key. Delete it to get a new one.")
    else:
        key_dir.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        _write_private(
            private_path,
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )

    jwks_path = key_dir / "jwks.json"
    if not jwks_path.exists():
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        jwks = {"keys": [{**jwk, "kid": KID, "use": "sig", "alg": "RS256"}]}
        jwks_path.write_text(json.dumps(jwks, indent=2), encoding="utf-8")
    return key


def create_token(role: str, key_dir: Path = KEY_DIR) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": [AUDIENCE],
        # The same user every time for a role, so conversations carry over to a new token.
        "sub": str(uuid.uuid5(uuid.NAMESPACE_URL, f"p4-dev-{role}")),
        "roles": [role],
        "status": "ACTIVE",
        "iat": now,
        "exp": now + LIFETIME_SECONDS,
        "jti": str(uuid.uuid4()),
        "sid": str(uuid.uuid4()),
    }
    key = load_or_create_key(key_dir)
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": KID})


def main() -> None:
    parser = argparse.ArgumentParser(description="Print a local dev token.")
    parser.add_argument("--role", choices=ROLES, default="LEARNER", type=str.upper)
    print(create_token(parser.parse_args().role))


if __name__ == "__main__":
    main()
