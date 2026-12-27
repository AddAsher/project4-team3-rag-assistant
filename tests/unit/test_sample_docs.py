"""The sample documents, their manifest, the evaluation questions and the loader."""

import json
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from app.domain.types import Role, Visibility
from scripts import load_sample_docs, ollama_check
from scripts.load_sample_docs import TIMED_OUT, LoadFailedError, load, main
from scripts.sample_docs import SAMPLE_DOCS, read_manifest

QUESTIONS = SAMPLE_DOCS.parent / "evaluation" / "questions.json"
NOT_UPLOADED = {"README.md", "manifest.json"}


def test_manifest_matches_the_folder() -> None:
    """read_manifest itself refuses an unknown source type or visibility."""
    documents = read_manifest()
    names = [document.path.name for document in documents]
    assert len(names) == len(set(names)) == 10
    assert set(names) == {path.name for path in SAMPLE_DOCS.iterdir()} - NOT_UPLOADED
    for document in documents:
        assert document.path.stat().st_size > 0
        assert (document.course_id is not None) == (document.visibility is Visibility.COURSE)
        if document.course_id is not None:
            assert str(UUID(document.course_id)) == document.course_id


def test_manifest_with_a_wrong_value_is_refused(tmp_path: Path) -> None:
    entry = {"file": "a.md", "source_type": "gossip", "visibility": "general", "course_id": None}
    (tmp_path / "manifest.json").write_text(json.dumps({"documents": [entry]}))
    with pytest.raises(ValueError, match="gossip"):
        read_manifest(tmp_path)


def test_questions_use_documents_from_the_manifest() -> None:
    names = {document.path.name for document in read_manifest()}
    cases = json.loads(QUESTIONS.read_text(encoding="utf-8"))["cases"]
    assert cases
    assert len({case["case_id"] for case in cases}) == len(cases)
    for case in cases:
        assert set(case["expected_sources"]) <= names, case["case_id"]
        assert case["user_role"] in set(Role)
        assert bool(case["expected_sources"]) != case["expected_abstention"], case["case_id"]


def test_ollama_check_reads_only_markdown_from_the_manifest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read = []
    original = Path.read_text

    def recording(path: Path, *args: str, **kwargs: str) -> str:
        read.append(path.name)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", recording)
    chunks = ollama_check.sample_chunks()
    assert [len(chunk) for chunk in chunks] == [900] * 5
    in_manifest = {d.path.name for d in read_manifest() if d.path.suffix == ".md"}
    assert set(read) - {"manifest.json"} == in_manifest


@pytest.fixture
def admin(client: TestClient, auth: Callable[..., dict[str, str]]) -> TestClient:
    client.headers.update(auth("ADMIN"))
    return client


def test_load_twice(admin: TestClient) -> None:
    for _ in range(2):
        uploads = load(admin, read_manifest(), 30)
        assert [item.status for item in uploads] == ["INDEXED"] * 10


def test_load_needs_an_admin(client: TestClient, auth: Callable[..., dict[str, str]]) -> None:
    client.headers.update(auth("LEARNER"))
    with pytest.raises(LoadFailedError, match=r"403 \(FORBIDDEN\)"):
        load(client, read_manifest(), 30)


def fake_api(statuses: dict[str, str], limited: int = 0) -> Callable[[httpx.Request], object]:
    """The document id is the file name. Refuses the first `limited` requests with a 429."""
    remaining = limited

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal remaining
        if remaining:
            remaining -= 1
            return httpx.Response(429, headers={"Retry-After": "0"})
        if request.method == "POST":
            name = request.read().split(b'filename="')[1].split(b'"')[0].decode()
            return httpx.Response(202, json={"document_id": name, "status": "QUEUED"})
        name = request.url.path.rsplit("/", 1)[1]
        body = {"status": statuses.get(name, "INDEXED"), "version": 1, "chunk_count": 2}
        return httpx.Response(200, json=body)

    return handle


def run_main(
    monkeypatch: pytest.MonkeyPatch, handle: Callable[[httpx.Request], object], *arguments: str
) -> int:
    real_client = httpx.Client
    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(load_sample_docs, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(load_sample_docs, "create_token", lambda role: f"token-{role}")
    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=transport, **kw))
    return main(["--base-url", "http://api.test", *arguments])


@pytest.mark.parametrize(
    ("statuses", "timeout", "code", "shown"),
    [
        ({}, "30", 0, "10 of 10"),
        ({"learner-faq.txt": "FAILED"}, "30", 1, "9 of 10"),
        ({"learner-faq.txt": "PROCESSING"}, "0.05", 1, TIMED_OUT),
    ],
)
def test_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    statuses: dict[str, str],
    timeout: str,
    code: int,
    shown: str,
) -> None:
    handle = fake_api(statuses, limited=2)
    assert run_main(monkeypatch, handle, "--timeout", timeout) == code
    assert shown in capsys.readouterr().out


def test_api_that_does_not_answer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    assert run_main(monkeypatch, refuse) == 1
    assert "No answer" in capsys.readouterr().out


@pytest.mark.parametrize("from_environment", [True, False])
def test_p3_login(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], from_environment: bool
) -> None:
    sent = []

    def post(url: str, json: dict[str, str], timeout: float) -> httpx.Response:
        sent.append((url, json))
        return httpx.Response(200, json={"accessToken": "p3-token"})

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://a:b@127.0.0.1:1/none")
    monkeypatch.setenv("P3_BASE_URL", "http://p3.test")
    monkeypatch.delenv("P3_ADMIN_PASSWORD", raising=False)
    if from_environment:
        monkeypatch.setenv("P3_ADMIN_PASSWORD", "typed-pw")
    monkeypatch.setattr(load_sample_docs.getpass, "getpass", lambda prompt: "typed-pw")
    monkeypatch.setattr(httpx, "post", post)

    seen = set()
    answer = fake_api({})

    def handle(request: httpx.Request) -> object:
        seen.add(request.headers["Authorization"])
        return answer(request)

    assert run_main(monkeypatch, handle, "--p3-login") == 0
    login = {"email": "admin1@lms.test", "password": "typed-pw"}
    assert sent == [("http://p3.test/api/v1/auth/login", login)]
    assert seen == {"Bearer p3-token"}
    assert "typed-pw" not in capsys.readouterr().out


def test_p3_refuses_the_login(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://a:b@127.0.0.1:1/none")
    monkeypatch.setenv("P3_ADMIN_PASSWORD", "wrong")
    refused = httpx.Response(401, json={"code": "INVALID_CREDENTIALS"})
    monkeypatch.setattr(httpx, "post", lambda *_, **__: refused)
    assert run_main(monkeypatch, fake_api({}), "--p3-login") == 1
    assert "401 (INVALID_CREDENTIALS)" in capsys.readouterr().out
