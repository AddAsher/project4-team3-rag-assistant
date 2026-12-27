# Services: which module owns which file

Create your file when you start on it, using these names. The interface each class must match is in
[`app/domain/interfaces.py`](../domain/interfaces.py), and `docs/DEVELOPMENT.md` explains how to
replace a stub.

| Module | File | Interface | Setting |
|---|---|---|---|
| M1 | `services/ingestion.py` | `IngestionService` | `INGESTION_IMPL` |
| M1 | `services/extraction.py` | `TextExtractor` | `INGESTION_IMPL` |
| M1 | `repositories/documents.py` | your own | |
| M1 | `workers/ingestion_worker.py` | exists; fill in `process_next_job` | |
| M2 | `services/chunking.py` | `Chunker` | `CHUNKING_IMPL` |
| M2 | `services/embeddings.py` | `EmbeddingProvider` | `EMBEDDING_IMPL` |
| M3 | `services/retrieval.py` | `Retriever` | `RETRIEVAL_IMPL` |
| M3 | `services/policy.py` | `PolicyService` | `POLICY_IMPL` |
| M3 | `repositories/vector_store.py` | `VectorStore` | `VECTOR_STORE_IMPL` |
| M4 | `services/rag.py` | `RagService` | `RAG_IMPL` |
| M4 | `services/citations.py` | your own | |
| M4 | `services/conversation.py` | `ConversationStore` | `CONVERSATION_IMPL` |
| M6 | `integrations/p3_client.py` | `P3Client` | `P3_CLIENT_IMPL` |
| M6 | `core/telemetry.py` | exists; fill in both functions | |
| M6 | `evaluation/` | your own | |

The API writes the audit log by itself (`api/audit.py`, `core/audit.py`), so your code doesn't have to.

M5 owns `api/`, `core/` (except `telemetry.py`), `schemas/`, `dependencies.py` and `main.py`.
