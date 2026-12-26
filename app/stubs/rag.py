"""M4 stubs: a fixed answer that cites what the configured Retriever really returned."""

import re
import threading
import uuid
from dataclasses import replace

from app.core.errors import NotFoundError
from app.domain.interfaces import ConversationStore, Retriever
from app.domain.types import Citation, Conversation, ConversationTurn, Principal, RagAnswer

NO_ANSWER = "[STUB] The approved sources do not contain enough information to answer this question."
MAX_TURNS = 10
_ABSTAIN = re.compile(r"\babstain\b", re.IGNORECASE)


class StubRagService:
    """Put the word "abstain" in a question to get the no-answer response."""

    def __init__(self, retriever: Retriever, conversations: ConversationStore, top_k: int) -> None:
        self._retriever = retriever
        self._conversations = conversations
        self._top_k = top_k

    def answer(
        self, question: str, principal: Principal, session_id: str | None, course_id: str | None
    ) -> RagAnswer:
        chunks = self._retriever.retrieve(question, principal, course_id, self._top_k)
        if _ABSTAIN.search(question):
            chunks = []
        sources = tuple(
            Citation(
                document=result.chunk.source_name,
                chunk_id=result.chunk.chunk_id,
                page=result.chunk.page,
                section=result.chunk.section,
            )
            for result in chunks
        )
        text = f"[STUB] Sample answer based on {len(sources)} source(s)." if sources else NO_ANSWER
        conversation = self._conversations.get_or_create(session_id, principal)
        self._conversations.append(conversation.session_id, principal, question, text)
        return RagAnswer(text, sources, bool(sources), conversation.session_id)


class StubConversationStore:
    def __init__(self) -> None:
        self._conversations: dict[str, Conversation] = {}
        self._lock = threading.Lock()

    def get_or_create(self, session_id: str | None, principal: Principal) -> Conversation:
        with self._lock:
            found = self._conversations.get(session_id) if session_id is not None else None
            if found is not None and found.user_id == principal.user_id:
                return found
            created = Conversation(f"session-{uuid.uuid4()}", principal.user_id)
            self._conversations[created.session_id] = created
            return created

    def append(self, session_id: str, principal: Principal, question: str, answer: str) -> None:
        with self._lock:
            found = self._conversations.get(session_id)
            if found is None or found.user_id != principal.user_id:
                raise NotFoundError()
            turns = (*found.turns, ConversationTurn(question, answer))[-MAX_TURNS:]
            self._conversations[session_id] = replace(found, turns=turns)
