"""Upload the sample documents through the API and wait until they are processed.

    python -m scripts.load_sample_docs
    python -m scripts.load_sample_docs --p3-login

The first form uses a dev token (scripts/dev_token.py). The second signs in to P3 at P3_BASE_URL as
the demo admin, for an API that accepts only real P3 tokens. It asks for the password, or reads it
from the environment variable P3_ADMIN_PASSWORD.

Running it again is harmless: a document that hasn't changed is recognised (M1).
"""

import argparse
import getpass
import os
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass

import httpx

from app.core.config import load_settings
from app.domain.types import DocumentState
from scripts.dev_token import create_token
from scripts.sample_docs import SampleDocument, read_manifest

P3_ADMIN = "admin1@lms.test"
P3_ADMIN_VARIABLE = "P3_ADMIN_PASSWORD"
FINISHED = {DocumentState.INDEXED, DocumentState.FAILED}
POLL_SECONDS = 2.0
REQUEST_TIMEOUT_SECONDS = 60
TIMED_OUT = "TIMED OUT"


class LoadFailedError(Exception):
    pass


@dataclass
class Upload:
    file: str
    document_id: str
    status: str
    version: int | None = None
    chunk_count: int | None = None


def _error_code(response: httpx.Response) -> str:
    try:
        return str(response.json()["code"])
    except (ValueError, KeyError, TypeError):
        return "no error code"


def _send(client: httpx.Client, method: str, url: str, deadline: float, **body: object) -> dict:
    """One request. Waits and tries again when the P3 gateway says that there were too many."""
    while True:
        response = client.request(method, url, **body)
        if response.status_code != 429:
            break
        retry_after = response.headers.get("Retry-After", "")
        wait = int(retry_after) if retry_after.isdigit() else 5
        if time.monotonic() + wait > deadline:
            break
        time.sleep(wait)
    if not response.is_success:
        raise LoadFailedError(
            f"{method} {url} answered {response.status_code} ({_error_code(response)})"
        )
    return dict(response.json())


def p3_token() -> str:
    base_url = load_settings().p3_base_url
    password = os.environ.get(P3_ADMIN_VARIABLE) or getpass.getpass(f"Password of {P3_ADMIN}: ")
    response = httpx.post(
        f"{base_url}/api/v1/auth/login",
        json={"email": P3_ADMIN, "password": password},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if not response.is_success:
        raise LoadFailedError(
            f"P3 refused the login: {response.status_code} ({_error_code(response)})"
        )
    return str(response.json()["accessToken"])


def upload(client: httpx.Client, document: SampleDocument, deadline: float) -> Upload:
    form = {
        "source_type": document.source_type.value,
        "visibility": document.visibility.value,
        "source_version": "1",
    }
    if document.course_id is not None:
        form["course_id"] = document.course_id
    accepted = _send(
        client,
        "POST",
        "/api/v1/documents",
        deadline,
        data=form,
        files={"file": (document.path.name, document.path.read_bytes())},
    )
    return Upload(document.path.name, accepted["document_id"], accepted["status"])


def load(
    client: httpx.Client, documents: Sequence[SampleDocument], timeout_seconds: float
) -> list[Upload]:
    """Uploads everything, then asks for each status until all are finished or the time is up."""
    deadline = time.monotonic() + timeout_seconds
    uploads = [upload(client, document, deadline) for document in documents]
    waiting = uploads
    while True:
        for item in waiting:
            found = _send(client, "GET", f"/api/v1/documents/{item.document_id}", deadline)
            item.status = found["status"]
            item.version = found["version"]
            item.chunk_count = found["chunk_count"]
        waiting = [item for item in waiting if item.status not in FINISHED]
        if not waiting:
            return uploads
        if time.monotonic() + POLL_SECONDS > deadline:
            for item in waiting:
                item.status = TIMED_OUT
            return uploads
        time.sleep(POLL_SECONDS)


def print_table(uploads: Sequence[Upload]) -> None:
    width = max(len(item.file) for item in uploads)
    print(f"{'File':<{width}}  {'Status':<10} Version  Chunks  Document id")
    for item in uploads:
        print(
            f"{item.file:<{width}}  {item.status:<10} {item.version!s:>7}  "
            f"{item.chunk_count!s:>6}  {item.document_id}"
        )


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload the sample documents.")
    parser.add_argument("--base-url", default="http://localhost:8000", help="address of the API")
    parser.add_argument("--p3-login", action="store_true", help="sign in to P3 as the demo admin")
    parser.add_argument("--timeout", type=float, default=600, help="seconds for everything")
    options = parser.parse_args(arguments)
    try:
        token = p3_token() if options.p3_login else create_token("ADMIN")
        with httpx.Client(
            base_url=options.base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=REQUEST_TIMEOUT_SECONDS,
        ) as client:
            uploads = load(client, read_manifest(), options.timeout)
    except LoadFailedError as error:
        print(f"[failed] {error}")
        return 1
    except httpx.HTTPError as error:
        print(f"[failed] No answer ({type(error).__name__}). Do the API and P3 run?")
        return 1
    print_table(uploads)
    indexed = sum(item.status == DocumentState.INDEXED for item in uploads)
    print(f"{indexed} of {len(uploads)} documents are INDEXED")
    return 0 if indexed == len(uploads) else 1


if __name__ == "__main__":
    sys.exit(main())
