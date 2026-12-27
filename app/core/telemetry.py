"""Metrics (M6). Both functions do nothing yet, but are already called in the right places."""

from typing import TYPE_CHECKING

from fastapi import FastAPI

if TYPE_CHECKING:
    # Only for the types: dependencies.py imports this file.
    from app.dependencies import Components


def instrument_app(app: FastAPI) -> None:
    """Called at the end of create_app. Middleware added here runs before all other middleware."""


def instrument_components(components: "Components") -> "Components":
    """Called at the end of build_components, by the API and the worker. Returns what they use.

    The components already hold references to each other. A wrapper around `embeddings`, for
    example, sees the worker's calls, but not those that the retriever makes.
    """
    return components
