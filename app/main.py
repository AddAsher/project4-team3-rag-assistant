"""Builds the app. Run it with: uvicorn --factory app.main:create_app"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from app.api.v1 import ask, documents, health, reindex
from app.core.audit import DatabaseAuditLog
from app.core.config import Settings, load_settings
from app.core.database import Database
from app.core.errors import UnhandledErrorMiddleware, register_error_handlers
from app.core.logging import configure_logging
from app.core.request_id import HEADER, RequestIdMiddleware
from app.core.security import build_token_verifier
from app.core.telemetry import instrument_app
from app.dependencies import Components, build_components


def create_app(settings: Settings | None = None, components: Components | None = None) -> FastAPI:
    """Tests may pass their own settings and components."""
    settings = settings or load_settings()
    configure_logging(settings, service="p4-rag-api")
    database = Database(settings)
    components = components or build_components(settings, database)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        database.close()

    app = FastAPI(
        title="P4 RAG Assistant API",
        version="0.1.0",
        description="Answers questions about approved LMS documents, with sources.",
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )
    app.state.components = components
    app.state.database = database
    app.state.audit_log = DatabaseAuditLog(database)
    app.state.token_verifier = build_token_verifier(settings)

    # The last one added runs first: request id, then CORS, then the catch-all for errors.
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_allowed_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", HEADER],
        expose_headers=[HEADER, "Retry-After"],
    )
    app.add_middleware(RequestIdMiddleware)

    register_error_handlers(app)
    for module in (health, ask, documents, reindex):
        app.include_router(module.router)
    _describe_validation_errors_as_400(app)
    # Last, so that M6's middleware runs first and sees every response.
    instrument_app(app)
    return app


def _describe_validation_errors_as_400(app: FastAPI) -> None:
    """FastAPI documents a 422 on every route by itself, but this API answers 400."""

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(
                title=app.title,
                version=app.version,
                description=app.description,
                routes=app.routes,
            )
            for path in schema["paths"].values():
                for operation in path.values():
                    operation["responses"].pop("422", None)
            for unused in ("HTTPValidationError", "ValidationError"):
                schema["components"]["schemas"].pop(unused, None)
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
