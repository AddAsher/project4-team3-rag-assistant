"""Request and response of POST /api/v1/ask (section 5.1 of the guide)."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=4000)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class AskRequest(BaseModel):
    # Unknown fields are refused, so sending user_id or role is an error and not silently ignored.
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "question": "What are the prerequisites for Java training?",
                "course_id": "JAVA-FS-01",
            }
        },
    )

    question: Question
    session_id: Identifier | None = None
    course_id: Identifier | None = None


class Source(BaseModel):
    document: str
    page: int | None = None
    section: str | None = None
    chunk_id: str


class AskResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "answer": "The prerequisites are ...",
                "sources": [
                    {"document": "java-course-guide.pdf", "page": 4, "chunk_id": "java-guide-004"}
                ],
                "grounded": True,
                "session_id": "session-123",
                "request_id": "req-456",
            }
        }
    )

    answer: str
    sources: list[Source]
    grounded: bool
    session_id: str | None = None
    request_id: str
