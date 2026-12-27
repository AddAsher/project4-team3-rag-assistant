"""Settings, read from environment variables and the local .env file."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class StartupError(RuntimeError):
    """The app is configured in a way that must not run."""


class AppEnv(StrEnum):
    LOCAL = "local"
    TEST = "test"
    DEV = "dev"
    QA = "qa"
    STAGING = "staging"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class Impl(StrEnum):
    STUB = "stub"
    REAL = "real"


class ModelProvider(StrEnum):
    OLLAMA = "ollama"


_SECONDS_PER_UNIT = {"": 1, "s": 1, "m": 60, "h": 3600}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        # .env also holds values that only Compose reads, such as P4_DB_PASSWORD.
        extra="ignore",
        # A bad DATABASE_URL must not print its password at startup.
        hide_input_in_errors=True,
        frozen=True,
    )

    app_env: AppEnv = AppEnv.LOCAL
    log_level: LogLevel = LogLevel.INFO

    database_url: SecretStr

    jwt_issuer: str = "lms-identity"
    jwt_audience: str = "lms-api"
    jwks_url: str = "http://localhost:8081/.well-known/jwks.json"
    jwks_file: Path | None = None

    p3_base_url: str = "http://localhost:8080"
    # Part of the time for one question, so less than the gateway's 60 seconds.
    p3_timeout_seconds: float = Field(default=5, gt=0, le=55)
    # 0 turns the cache off. A longer time also keeps access longer after an enrolment ends.
    enrolment_cache_seconds: int = Field(default=30, ge=0)

    top_k: int = Field(default=5, ge=1, le=50)
    chunk_size: int = Field(default=900, ge=1)
    chunk_overlap: int = Field(default=150, ge=0)
    max_upload_mb: int = Field(default=20, ge=1)

    # Uploaded files. The API and the worker must see the same folder.
    storage_dir: Path = Path("storage")
    max_pdf_pages: int = Field(default=300, ge=1)
    # Kubernetes restarts the worker after two minutes without a sign of life.
    extraction_timeout_seconds: float = Field(default=60, gt=0, le=100)
    ingestion_max_attempts: int = Field(default=3, ge=1)

    # 0 is off. Similarity scores go up to 1.
    retrieval_min_score: float = Field(default=0, ge=0, le=1)
    history_turns: int = Field(default=3, ge=0)
    session_ttl_minutes: int = Field(default=60, ge=1)

    # The models run in Ollama (docs/ASSUMPTIONS.md, A-13).
    llm_provider: ModelProvider = ModelProvider.OLLAMA
    embedding_provider: ModelProvider = ModelProvider.OLLAMA
    ollama_base_url: str = Field(default="http://localhost:11434", pattern=r"^https?://")
    llm_model: str = "llama3.2:3b"
    embedding_model: str = "nomic-embed-text"
    # Stored with every vector. Search uses only vectors of this model and version.
    embedding_model_version: str = Field(default="v1.5", min_length=1)
    # The database column has this size too (app/models/tables.py).
    embedding_dimension: int = Field(default=768, ge=1)
    # The P3 gateway gives up after 60 seconds, and connecting also takes time.
    llm_timeout_seconds: float = Field(default=50, gt=0, le=55)
    # Always sent to Ollama, which silently cuts longer prompts.
    llm_context_tokens: int = Field(default=4096, ge=256)
    llm_max_output_tokens: int = Field(default=400, ge=1)
    llm_temperature: float = Field(default=0, ge=0, le=2)
    # Seconds, or a number with s, m or h. -1 keeps the model loaded until Ollama stops.
    ollama_keep_alive: str = Field(default="30m", pattern=r"^(-1|\d+[smh]?)$")

    # NoDecode: read as plain comma-separated text, not as JSON.
    cors_allowed_origins: Annotated[tuple[str, ...], NoDecode] = ("http://localhost:5173",)

    ingestion_impl: Impl = Impl.STUB
    chunking_impl: Impl = Impl.STUB
    embedding_impl: Impl = Impl.STUB
    vector_store_impl: Impl = Impl.STUB
    retrieval_impl: Impl = Impl.STUB
    policy_impl: Impl = Impl.STUB
    rag_impl: Impl = Impl.STUB
    conversation_impl: Impl = Impl.STUB
    p3_client_impl: Impl = Impl.STUB

    @property
    def stubs_allowed(self) -> bool:
        return self.app_env not in (AppEnv.STAGING, AppEnv.PRODUCTION)

    @property
    def docs_enabled(self) -> bool:
        return self.app_env is not AppEnv.PRODUCTION

    @property
    def ollama_keep_alive_seconds(self) -> int:
        number = self.ollama_keep_alive.rstrip("smh")
        return int(number) * _SECONDS_PER_UNIT[self.ollama_keep_alive.removeprefix(number)]

    @field_validator("database_url")
    @classmethod
    def _use_psycopg3(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must start with postgresql+psycopg://")
        return value

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(origin.strip() for origin in value.split(",") if origin.strip())
        return value

    @field_validator("cors_allowed_origins")
    @classmethod
    def _no_wildcard(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any("*" in origin for origin in value):
            raise ValueError("CORS_ALLOWED_ORIGINS must list exact origins, not a wildcard")
        return value

    @model_validator(mode="after")
    def _check_combinations(self) -> Self:
        if self.jwks_file is not None and self.app_env not in (AppEnv.LOCAL, AppEnv.TEST):
            raise ValueError("JWKS_FILE holds local dev keys: only allowed in local or test")
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        if self.llm_max_output_tokens >= self.llm_context_tokens:
            raise ValueError("LLM_MAX_OUTPUT_TOKENS must be smaller than LLM_CONTEXT_TOKENS")
        return self


def load_settings() -> Settings:
    return Settings()
