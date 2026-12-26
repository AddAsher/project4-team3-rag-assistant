"""Health checks for people, Compose and later Kubernetes. Public: they reveal nothing else."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.database import Database, get_database
from app.core.errors import error_responses

router = APIRouter(tags=["Health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


@router.get("/health", summary="Is the process running?")
def health() -> HealthResponse:
    return HealthResponse()


@router.get(
    "/health/ready",
    summary="Can it serve requests? (checks Postgres)",
    responses=error_responses(503),
)
def ready(database: Annotated[Database, Depends(get_database)]) -> HealthResponse:
    # A connection error becomes a 503 in core/errors.py.
    database.check()
    return HealthResponse()
