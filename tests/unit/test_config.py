from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Impl, Settings

URL = "postgresql+psycopg://user:s3cret-pw@db:5432/x"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def make(**values: object) -> Settings:
    return Settings(_env_file=None, **{"database_url": URL, **values})


def test_defaults() -> None:
    settings = make()
    assert settings.jwt_issuer == "lms-identity"
    assert settings.jwt_audience == "lms-api"
    assert (settings.top_k, settings.chunk_size, settings.chunk_overlap) == (5, 900, 150)
    assert settings.cors_allowed_origins == ("http://localhost:5173",)
    assert settings.jwks_file is None
    assert settings.rag_impl is Impl.STUB


def test_model_defaults() -> None:
    settings = make()
    assert (settings.llm_provider, settings.embedding_provider) == ("ollama", "ollama")
    assert settings.ollama_base_url == "http://localhost:11434"
    assert (settings.llm_model, settings.embedding_model) == ("llama3.2:3b", "nomic-embed-text")
    assert settings.embedding_dimension == 768
    assert settings.llm_timeout_seconds == 50
    assert (settings.llm_context_tokens, settings.llm_max_output_tokens) == (4096, 400)
    assert settings.llm_temperature == 0


def test_module_defaults() -> None:
    settings = make()
    assert settings.storage_dir == Path("storage")
    assert (settings.max_pdf_pages, settings.extraction_timeout_seconds) == (300, 60)
    assert settings.ingestion_max_attempts == 3
    assert settings.embedding_model_version == "v1.5"
    assert settings.retrieval_min_score == 0
    assert (settings.history_turns, settings.session_ttl_minutes) == (3, 60)
    assert (settings.p3_timeout_seconds, settings.enrolment_cache_seconds) == (5, 30)


def test_example_file_shows_the_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    example = Settings(_env_file=".env.example")
    special = {"database_url", "jwks_file"}
    assert example.model_dump(exclude=special) == make().model_dump(exclude=special)


@pytest.mark.parametrize(
    ("value", "seconds"), [("30m", 1800), ("45s", 45), ("2h", 7200), ("90", 90), ("-1", -1)]
)
def test_keep_alive(value: str, seconds: int) -> None:
    assert make(ollama_keep_alive=value).ollama_keep_alive_seconds == seconds


def test_database_url_is_required() -> None:
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)


def test_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://a.test, http://b.test")
    monkeypatch.setenv("JWKS_FILE", "")
    settings = Settings(_env_file=None)
    assert settings.cors_allowed_origins == ("http://a.test", "http://b.test")
    assert settings.jwks_file is None


@pytest.mark.parametrize("env", ["dev", "qa", "staging", "production"])
def test_jwks_file_is_only_for_local_and_test(env: str) -> None:
    with pytest.raises(ValidationError, match="JWKS_FILE"):
        make(app_env=env, jwks_file="secrets/dev/jwks.json")


@pytest.mark.parametrize(
    "values",
    [
        {"cors_allowed_origins": "*"},
        {"chunk_size": 100, "chunk_overlap": 100},
        {"database_url": "postgresql://user:s3cret-pw@db/x"},
        {"rag_impl": "maybe"},
        {"llm_provider": "openai"},
        {"embedding_provider": "openai"},
        # The P3 gateway gives up after 60 seconds.
        {"llm_timeout_seconds": 60},
        {"llm_context_tokens": 512, "llm_max_output_tokens": 512},
        {"ollama_keep_alive": "a while"},
        {"ollama_base_url": "localhost:11434"},
        {"max_pdf_pages": 0},
        {"extraction_timeout_seconds": 0},
        # Kubernetes would restart the worker first.
        {"extraction_timeout_seconds": 120},
        {"ingestion_max_attempts": 0},
        {"embedding_model_version": ""},
        {"retrieval_min_score": -0.1},
        {"retrieval_min_score": 1.1},
        {"history_turns": -1},
        {"session_ttl_minutes": 0},
        {"p3_timeout_seconds": 0},
        {"p3_timeout_seconds": 60},
        {"enrolment_cache_seconds": -1},
    ],
)
def test_invalid_values_are_rejected(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make(**values)


def test_password_is_never_shown() -> None:
    assert "s3cret-pw" not in repr(make())
    with pytest.raises(ValidationError) as caught:
        make(database_url="mysql://user:s3cret-pw@db/x")
    assert "s3cret-pw" not in str(caught.value)
