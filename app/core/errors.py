"""Errors: the exceptions to raise, and the handlers that turn them into P3's response body.

Raise one of the AppError subclasses below from any service. The messages are shown to users, so
never put submitted values, SQL, class names or document text in them.
"""

import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.request_id import current_request_id
from app.schemas.errors import ErrorResponse, FieldErrorItem

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base class. Use a subclass."""

    status = 500
    code = "INTERNAL_ERROR"
    default_message = "Something went wrong. Try again later"

    def __init__(
        self,
        message: str | None = None,
        *,
        headers: Mapping[str, str] | None = None,
        field_errors: Sequence[FieldErrorItem] = (),
    ) -> None:
        self.message = message or self.default_message
        self.headers = dict(headers or {})
        self.field_errors = list(field_errors)
        super().__init__(self.message)


class ValidationFailedError(AppError):
    """Input that is invalid in a way the request model can't check."""

    status = 400
    code = "VALIDATION_FAILED"
    default_message = "The request is not valid"


class UnauthorizedError(AppError):
    status = 401
    code = "UNAUTHORIZED"
    default_message = "Authentication required"

    def __init__(self) -> None:
        super().__init__(headers={"WWW-Authenticate": "Bearer"})


class InvalidTokenError(AppError):
    status = 401
    code = "INVALID_TOKEN"
    default_message = "The access token is invalid or has expired"

    def __init__(self) -> None:
        super().__init__(headers={"WWW-Authenticate": 'Bearer error="invalid_token"'})


class ForbiddenError(AppError):
    status = 403
    code = "FORBIDDEN"
    default_message = "Access denied"


class NotFoundError(AppError):
    status = 404
    code = "NOT_FOUND"
    default_message = "The requested resource was not found"


class MethodNotAllowedError(AppError):
    status = 405
    code = "METHOD_NOT_ALLOWED"
    default_message = "This method is not supported here"


class FileTooLargeError(AppError):
    status = 413
    code = "FILE_TOO_LARGE"
    default_message = "The file is too large"


class UnsupportedFileError(AppError):
    status = 415
    code = "UNSUPPORTED_FILE_TYPE"
    default_message = "This file type is not supported"


class RateLimitedError(AppError):
    status = 429
    code = "RATE_LIMITED"
    default_message = "Too many requests. Try again later"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(headers={"Retry-After": str(retry_after_seconds)})


class ServiceUnavailableError(AppError):
    """A dependency (database, P3, LLM provider) is down."""

    status = 503
    code = "SERVICE_UNAVAILABLE"
    default_message = "This service is temporarily unavailable. Try again later"


_ERRORS: tuple[type[AppError], ...] = (
    ValidationFailedError,
    UnauthorizedError,
    InvalidTokenError,
    ForbiddenError,
    NotFoundError,
    MethodNotAllowedError,
    FileTooLargeError,
    UnsupportedFileError,
    RateLimitedError,
    ServiceUnavailableError,
    AppError,
)

_DATABASE_DOWN = (OperationalError, InterfaceError, PoolTimeoutError)

# Pydantic messages that never contain the submitted value. Anything else becomes "Invalid value".
_SAFE_VALIDATION_TYPES = frozenset(
    {
        "missing",
        "extra_forbidden",
        "string_type",
        "string_too_short",
        "string_too_long",
        "int_type",
        "int_parsing",
        "enum",
        "list_type",
        "too_short",
        "too_long",
        "greater_than",
        "greater_than_equal",
        "less_than",
        "less_than_equal",
        "value_error",
    }
)
_MAX_FIELD_LENGTH = 100


def _response(
    request: Request,
    status: int,
    code: str,
    message: str,
    headers: Mapping[str, str] | None = None,
    field_errors: Sequence[FieldErrorItem] = (),
) -> JSONResponse:
    body = ErrorResponse(
        timestamp=datetime.now(UTC),
        status=status,
        code=code,
        message=message,
        path=request.url.path,
        traceId=current_request_id(),
        fieldErrors=list(field_errors),
    )
    return JSONResponse(body.model_dump(mode="json"), status_code=status, headers=headers)


def _error_response(request: Request, error: AppError) -> JSONResponse:
    return _response(
        request, error.status, error.code, error.message, error.headers, error.field_errors
    )


def _known_error(exc: HTTPException) -> type[AppError]:
    by_status = {error.status: error for error in _ERRORS if error is not InvalidTokenError}
    fallback = AppError if exc.status_code >= 500 else ValidationFailedError
    return by_status.get(exc.status_code, fallback)


def error_code_of(exc: Exception) -> str:
    """The code that the handlers below put in the response for this exception."""
    if isinstance(exc, AppError):
        return exc.code
    if isinstance(exc, RequestValidationError):
        return ValidationFailedError.code
    if isinstance(exc, HTTPException):
        return _known_error(exc).code
    if isinstance(exc, _DATABASE_DOWN):
        return ServiceUnavailableError.code
    return AppError.code


# Starlette types these as Exception, but each gets only the class it is registered for.


async def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    exc = cast(AppError, exc)
    level = logging.ERROR if exc.status >= 500 else logging.INFO
    logger.log(level, "Request failed", extra={"error_code": exc.code})
    return _error_response(request, exc)


def _field_error(error: Mapping[str, Any]) -> FieldErrorItem:
    kind = error["type"]
    if kind == "json_invalid":
        return FieldErrorItem(field="body", message="The body is not valid JSON")
    location = [str(part) for part in error["loc"]]
    if len(location) > 1:
        location = location[1:]  # drop "body", "query" or "path"
    message = "Invalid value"
    if kind in _SAFE_VALIDATION_TYPES:
        message = error["msg"].removeprefix("Value error, ")
    return FieldErrorItem(field=".".join(location)[:_MAX_FIELD_LENGTH], message=message)


async def _handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    exc = cast(RequestValidationError, exc)
    error = ValidationFailedError(field_errors=[_field_error(e) for e in exc.errors()])
    return await _handle_app_error(request, error)


async def _handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    """Errors raised by the framework itself: unknown path, wrong method, broken form data."""
    exc = cast(HTTPException, exc)
    known = _known_error(exc)
    logger.info("Request failed", extra={"error_code": known.code})
    # The framework's own detail text is not used: it may repeat what was sent.
    return _response(
        request, exc.status_code, known.code, known.default_message, headers=exc.headers
    )


async def _handle_database_down(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Database unavailable", exc_info=exc)
    return await _handle_app_error(request, ServiceUnavailableError())


class UnhandledErrorMiddleware:
    """Turns any unexpected exception into a generic 500.

    A normal Exception handler would run outside RequestIdMiddleware (so without a request id), and
    the server would then log the exception text, which can contain user input.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def track_start(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, track_start)
        except Exception as exc:
            logger.error("Unhandled error", exc_info=exc, extra={"error_code": AppError.code})
            if not started:
                await _error_response(Request(scope), AppError())(scope, receive, send)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(HTTPException, _handle_http_exception)
    for database_error in _DATABASE_DOWN:
        app.add_exception_handler(database_error, _handle_database_down)


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """The `responses=` argument for a route, so Swagger documents its errors."""
    return {
        status: {
            "model": ErrorResponse,
            "description": ", ".join(e.code for e in _ERRORS if e.status == status),
        }
        for status in statuses
    }
