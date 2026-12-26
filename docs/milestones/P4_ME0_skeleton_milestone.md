# Milestone ME0: Skeleton, Contracts and Stubs (P4 RAG Assistant, Team 3)

> **For Claude Code.** Read this whole file before changing anything. Also read the P4 design guide in `docs/` (`P4_Enterprise_RAG_Design_HLD_LLD_Backlogs_Implementation_Guide.docx`), mainly sections 2, 4, 5, 6.1, 9.2–9.4 and Appendices A–B. Do the tasks in order, run the checks after each one, and stop and report if a check fails and you can't fix it without breaking a rule below.
>
> Naming: ME0, ME1… are Albert's milestones. **M1–M6 are team modules.** Albert owns **M5 (FastAPI, auth, integration)** and is integration lead.

## Goal

Build the base that all six members work from:

- a FastAPI app that runs locally and in Docker, with Postgres + pgvector;
- **real** P3 token validation and role checks;
- every endpoint in the guide, with final request and response models;
- a typed **interface** for each module, with a **stub** behind it, so the whole API works today with sample data and each teammate replaces their own stub.

Covers PB-18 and the M5 rows of Sprint 1 (§11.1), and prepares PB-10.

**Not in this milestone:** real extraction, chunking, embeddings, vector search, LLM calls, the React chat page, the P3 gateway route, Kubernetes, Terraform, Prometheus metrics.

## Module owners

| Module | Owns | Files |
|---|---|---|
| M1 | Ingestion, extraction, lifecycle, duplicates, worker logic | `services/ingestion.py`, `services/extraction.py`, `repositories/documents.py`, `workers/` |
| M2 | Chunking, embeddings, reindex | `services/chunking.py`, `services/embeddings.py` |
| M3 | Vector store, retrieval, access filters | `services/retrieval.py`, `services/policy.py`, `repositories/vector_store.py` |
| M4 | RAG orchestration, prompts, citations, abstention, conversation | `services/rag.py`, `services/citations.py`, `services/conversation.py` |
| M5 (Albert) | API, auth, errors, Swagger, P3/React contract, repo setup | `api/`, `core/`, `schemas/`, `dependencies.py`, `main.py` |
| M6 | P3 client, evaluation, metrics | `integrations/p3_client.py`, `evaluation/`, `core/telemetry.py` |

Use module numbers, not people's names, in the repo. Assignments may still change.

## Git rules

- **You make the commits. Albert pushes.** You may run `git status`, `diff`, `log`, `show`, `add` and `commit`.
- **Never** run `push`, `pull`, `fetch`, `merge`, `rebase`, `reset`, `checkout`/`switch`, `stash`, `restore`, `revert`, `tag`, or anything that rewrites history.
- Before starting, run `git status` and `git branch --show-current`. You should be on Albert's M5 module branch (planned name `module/m5-api`), never `main` or `dev`. The only uncommitted files allowed are this milestone file and the design guide in `docs/`; include them in commit 1. Otherwise stop and report.
- Make exactly the commits listed under "Commits". Never commit `.env`, `.venv/`, `secrets/`, keys, caches or `.claude/`.

## Hard rules

1. **Python 3.12 or newer.** Albert's machine has 3.14; use it for the local `.venv` and don't ask him to install another version. Docker and CI use 3.12, matching the guide's Dockerfile, so set ruff and mypy to target 3.12 and don't use newer syntax. If a package won't install on 3.14, run that check in Docker and report it.
2. **Windows PowerShell.** All documented commands must work in PowerShell 5.1.
3. **Synchronous code.** Routes are `def`, not `async def`, and interfaces and database access are sync. FastAPI runs sync routes in a thread pool. This is easier for the team to work with, and it avoids psycopg's async mode, which doesn't work with Windows' default event loop. Middleware and exception handlers may be async where the framework needs it.
4. **Never trust identity from the request.** User id, role and visibility scope come only from the verified token.
5. **Stubs are never silent.** Log a WARNING at startup listing every active stub. Startup must **fail** if any stub is active when `APP_ENV` is `staging` or `production`.
6. **Check current library versions** instead of relying on memory. Don't add LangChain, an LLM SDK, parser libraries or telemetry libraries yet; their owners add them.
7. **Never log** tokens, keys, questions, answers or document text.
8. **Docker must be running.** Check with `docker info`; if it isn't, stop and ask.

## Tasks

### Task 1: Project setup

- Create this structure, keeping existing files:

```
app/
├── main.py                 app factory create_app()
├── dependencies.py         builds each interface: stub or real
├── api/v1/                 health.py, ask.py, documents.py, reindex.py
├── core/                   config.py, security.py, errors.py, logging.py, request_id.py, database.py
├── schemas/                ask.py, documents.py, errors.py
├── domain/                 types.py (dataclasses), interfaces.py (Protocols)
├── models/                 SQLAlchemy tables
├── services/               README.md: which module owns which file
├── repositories/
├── integrations/
├── stubs/                  one file per module
└── workers/                ingestion_worker.py
migrations/                 Alembic
evaluation/                 README.md only (M6)
sample_docs/                2–3 short, made-up Markdown course documents
tests/                      unit/, integration/, security/, evaluation/
scripts/                    dev_token.py
docs/                       ASSUMPTIONS.md, DEVELOPMENT.md, milestones/
.github/workflows/ci.yml
```

- Don't create empty placeholder modules for teammates. `services/README.md` lists the file names to use.
- **`pyproject.toml`:** `requires-python = ">=3.12"`, runtime dependencies, a `dev` extra, and settings for ruff, mypy and pytest.
  - Runtime: `fastapi`, `uvicorn[standard]`, `pydantic-settings`, `sqlalchemy`, `psycopg[binary]`, `pgvector`, `alembic`, `python-multipart`, `pyjwt[crypto]`, `httpx`.
  - Dev: `pytest`, `pytest-cov`, `ruff`, `mypy`.
- **`requirements.txt`** and **`requirements-dev.txt`:** pinned, generated with `uv pip compile --universal`. A plain compile on Windows would leave out Linux-only packages that the Docker image needs. Document the command.
- **`.gitignore`:** keep the Python template. Add `secrets/`, `storage/`, `.claude/`, `.idea/`, `.vscode/`. Make sure `.env.example` is not ignored.
- **`.gitattributes`:** text files normalised, `*.sh` always LF.

### Task 2: Settings, logging, errors

- **`core/config.py`** (pydantic-settings, reads `.env`):

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `local` | `local`, `test`, `dev`, `qa`, `staging`, `production` |
| `LOG_LEVEL` | `INFO` | |
| `DATABASE_URL` | none | required |
| `JWT_ISSUER` | `lms-identity` | P3 value |
| `JWT_AUDIENCE` | `lms-api` | P3 value |
| `JWKS_URL` | `http://localhost:8081/.well-known/jwks.json` | P3 identity-service |
| `JWKS_FILE` | empty | local dev keys; allowed only when `APP_ENV` is `local` or `test`, otherwise startup fails |
| `P3_BASE_URL` | `http://localhost:8080` | P3 gateway |
| `TOP_K`, `CHUNK_SIZE`, `CHUNK_OVERLAP` | 5, 900, 150 | the guide's starting values |
| `MAX_UPLOAD_MB` | 20 | enforced by M1 |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173` | no wildcard |
| `INGESTION_IMPL`, `CHUNKING_IMPL`, `EMBEDDING_IMPL`, `VECTOR_STORE_IMPL`, `RETRIEVAL_IMPL`, `POLICY_IMPL`, `RAG_IMPL`, `CONVERSATION_IMPL`, `P3_CLIENT_IMPL` | `stub` | `stub` or `real` |

- **`core/request_id.py`:** same rule as P3. Accept `X-Request-Id` if it is 1–64 characters of `[A-Za-z0-9-]`, otherwise generate a UUID. Put it in a context variable and echo it in the response header.
- **`core/logging.py`:** JSON logs with timestamp, level, service, environment, request id, message, and error code when there is one.
- **`core/errors.py`:** the same body as P3, so React handles both the same way: `timestamp, status, code, message, path, traceId, fieldErrors`. Use the request id as `traceId` for now.

| Case | Status | Code |
|---|---|---|
| Invalid body, query or form | **400** (override FastAPI's default 422; the guide says 400) | `VALIDATION_FAILED`, with `fieldErrors` |
| No token | 401 | `UNAUTHORIZED`, with `WWW-Authenticate: Bearer` |
| Bad or expired token | 401 | `INVALID_TOKEN`, with `WWW-Authenticate: Bearer` |
| Wrong role | 403 | `FORBIDDEN` |
| Not found | 404 | `NOT_FOUND` |
| Wrong method | 405 | `METHOD_NOT_ALLOWED` |
| Too large | 413 | `FILE_TOO_LARGE` |
| Unsupported file | 415 | `UNSUPPORTED_FILE_TYPE` |
| Rate limited | 429 | `RATE_LIMITED`, with `Retry-After` |
| Provider or dependency down | 503 | `SERVICE_UNAVAILABLE` |
| Anything else | 500 | `INTERNAL_ERROR`, generic message |

  Provide exception classes teammates can raise, such as `NotFoundError` and `UnsupportedFileError`. Never return stack traces, SQL or class names. `fieldErrors` must not echo the submitted value.

### Task 3: Authentication (write the tests first)

- **P3 token facts:** RS256; header `kid`; claims `sub` (UUID), `roles` (array such as `["LEARNER"]`), `status`, `iat`, `exp`, `jti`, `sid`, `iss`, `aud`. Roles are `LEARNER`, `TRAINER`, `ADMIN`.
- **`core/security.py`:**
  - `get_current_principal` returns `Principal(user_id, roles, access_token)`. Exclude `access_token` from `repr`. M6's client needs it for P3 calls.
  - Pin the algorithm to `RS256`. Require and check `exp`, `iat`, `sub`, `iss`, `aud`. Allow at most 60 seconds of clock skew.
  - Cache JWKS for 5 minutes and refetch when the `kid` is unknown. Limit how often unknown `kid`s can trigger a refetch.
  - JWKS unreachable → 503, not 401.
  - `require_roles(...)` dependency for role checks. Unknown roles grant nothing.
- **`scripts/dev_token.py`**, so teammates don't have to run the whole P3 stack:
  - creates a local RSA key pair and JWKS file in `secrets/dev/` on first use;
  - `python scripts/dev_token.py --role LEARNER` prints a token with P3's claims, issuer and audience, with a 1-hour expiry.
- **Tests:** valid token for each role; missing token; malformed; expired; wrong issuer; wrong audience; wrong key; `alg: none`; HS256 signed with the public key; missing `sub`; unknown `kid` triggers a refetch; JWKS down → 503; `JWKS_FILE` in `production` → startup fails.
- Keep shortened **red → green** output for token validation, for the presentation.

### Task 4: Domain types and interfaces

`domain/types.py` holds frozen dataclasses, and `domain/interfaces.py` holds one `Protocol` per component. Each has a docstring stating its owner, what it must do, and which errors it raises. Starting point (improve names or types if needed, and report changes):

```python
class IngestionService(Protocol):        # M1
    def submit(self, upload: DocumentUpload, principal: Principal) -> DocumentStatus: ...
    def get_status(self, document_id: str, principal: Principal) -> DocumentStatus: ...
    def request_reindex(self, document_ids: list[str], principal: Principal) -> list[DocumentStatus]: ...

class TextExtractor(Protocol):           # M1
    def extract(self, content: bytes, source_type: SourceFormat) -> list[ExtractedSection]: ...

class Chunker(Protocol):                 # M2
    def chunk(self, document: DocumentRef, sections: list[ExtractedSection]) -> list[Chunk]: ...

class EmbeddingProvider(Protocol):       # M2
    model: str
    model_version: str
    dimension: int
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...

class VectorStore(Protocol):             # M3
    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], model: str, model_version: str) -> None: ...
    def search(self, vector: list[float], access: AccessFilter, top_k: int) -> list[RetrievedChunk]: ...
    def delete_document(self, document_id: str, version: int | None = None) -> None: ...

class PolicyService(Protocol):           # M3
    def access_filter_for(self, principal: Principal, course_id: str | None) -> AccessFilter: ...

class Retriever(Protocol):               # M3
    def retrieve(self, question: str, principal: Principal, course_id: str | None, top_k: int) -> list[RetrievedChunk]: ...

class RagService(Protocol):              # M4
    def answer(self, question: str, principal: Principal, session_id: str | None, course_id: str | None) -> RagAnswer: ...

class ConversationStore(Protocol):       # M4
    def get_or_create(self, session_id: str | None, principal: Principal) -> Conversation: ...
    def append(self, session_id: str, principal: Principal, question: str, answer: str) -> None: ...

class P3Client(Protocol):                # M6
    def enrolled_course_ids(self, principal: Principal) -> set[str]: ...
```

- `Chunk` carries the §4.4 metadata except `tenant_id` (see A-05), plus its text.
- `AccessFilter` is **required** by `VectorStore.search`, with no default, so nobody can search without a filter. An empty filter matches nothing.
- `DocumentState` is an enum with the eight states in §4.3.

### Task 5: Stubs and wiring

- One stub file per module in `app/stubs/`, with short, obviously fake sample data ("[STUB] …"). Stubs keep state in memory and never call the network.
- `StubRagService` calls the configured `Retriever`, so M3 and M4 can each test against the other's stub. It returns citations only for chunks it received. If there are no chunks, or the question contains the word `abstain`, it returns the no-answer response with `grounded=false` and no sources. The chat page can use that to build the abstention state.
- `StubRetriever` and `StubVectorStore` must respect the access filter: a learner never receives a `trainer` chunk.
- `StubIngestionService` returns `QUEUED` on submit, and `INDEXED` on the next status call. Unknown id → 404.
- **`dependencies.py`** is the only place that chooses stub or real, from the `*_IMPL` settings. `real` without an implementation fails at startup with a message naming the setting and the owning module.
- Tests override these through FastAPI's `dependency_overrides`.

### Task 6: Endpoints

| Endpoint | Who | Result |
|---|---|---|
| `GET /health` | public | 200 `{"status":"ok"}`; no dependency checks |
| `GET /health/ready` | public | 200, or 503 if Postgres is unreachable |
| `POST /api/v1/ask` | any authenticated role | 200 `AskResponse` |
| `POST /api/v1/documents` | ADMIN | 202 `{document_id, status, status_url}`; multipart |
| `GET /api/v1/documents/{id}` | ADMIN | 200 `{document_id, status, version, chunk_count}` |
| `POST /api/v1/reindex` | ADMIN | 202 with the status of each document |

- Models follow §5.1, §5.2 and Appendix B exactly, in snake_case. `question` is 3–4000 characters after trimming.
- Reject unknown fields in JSON bodies, so sending `user_id` or `role` gives 400.
- Upload form fields: `file`, `source_type`, `course_id` (optional), `visibility`, `source_version`. `visibility=course` requires `course_id`.
- `document_ids` in reindex: 1–50, unique.
- Routers only translate HTTP to and from the interfaces. No business logic.
- Swagger at `/docs` with an **Authorize** button, examples, and documented error responses. Turn off `/docs`, `/redoc` and `/openapi.json` in `production`.

### Task 7: Database

- **`core/database.py`:** engine and a session dependency.
- **Alembic**, reading `DATABASE_URL` from settings.
- **Migration 0001** enables the `vector` extension and creates the four tables that M1, M2 and M3 all share, so nobody waits on another member's table:

| Table | Main columns |
|---|---|
| `document` | `id`, `version` (primary key together), `source_name`, `source_type`, `checksum`, `status`, `visibility`, `course_id`, `object_key`, `is_active`, `created_by`, timestamps; at most one active version per `id` (partial unique index) |
| `ingestion_job` | `id`, `document_id` + `document_version`, `status`, `attempts`, `error_code`, timestamps |
| `chunk` | `id`, `document_id` + `document_version`, `ordinal`, `page`, `section`, `token_count`, `content`, `content_hash`, `metadata` (jsonb); unique on document, version and ordinal |
| `embedding` | `chunk_id`, `model`, `model_version`, `vector`, `created_at`; primary key on the first three |

- Leave `embedding.vector` without a fixed dimension, because the model isn't chosen yet. M2 and M3 add the dimension and index in a later migration. SQLAlchemy reserves the attribute name `metadata`, so map that column under another attribute name.
- `conversation` (M4) and `audit_event` (M5) come later.
- **Tests** against real Postgres: upgrade → downgrade → upgrade works; the extension exists; a second active version is rejected; a vector can be inserted and compared.

### Task 8: Worker, Docker, Compose

- **`workers/ingestion_worker.py`:** runs with `python -m app.workers.ingestion_worker`. It starts, logs that job processing isn't implemented, waits, and shuts down cleanly on SIGTERM. M1 adds the processing, using the `ingestion_job` table as the queue (`FOR UPDATE SKIP LOCKED`).
- **`Dockerfile`:** based on §9.3; `python:3.12-slim`, non-root user, port 8000. The same image runs the API, the worker and the migrations. Add a `.dockerignore`.
- **`compose.yml`** (project name `p4-rag`):
  - `db`: `pgvector/pgvector:pg16`, named volume, healthcheck, host port **5433**, because P3 already uses 5432;
  - `migrate`: runs `alembic upgrade head` once;
  - `api`: port 8000, starts after `migrate` succeeds, healthcheck using Python (the slim image has no curl);
  - `worker`.
  - Bind all published ports to `127.0.0.1`.
- **`.env.example`:** every variable, with fake values. Inside Compose, override `DATABASE_URL` to use host `db` and port 5432.
- With `secrets/dev/` mounted read-only, tokens from `dev_token.py` must work against the container.

### Task 9: CI

`.github/workflows/ci.yml`, on pull requests to `dev` and `main` and pushes to `dev`:
- ruff check, ruff format check, mypy, pytest with a `pgvector/pgvector:pg16` service, coverage report with an **80% minimum**, Docker build.
- Minimal `permissions: contents: read`. No secrets needed.

### Task 10: Docs

- **`README.md`:** what the project is, a small architecture diagram in Mermaid, quick start (Compose, then get a token, then call `/ask` in Swagger), and links.
- **`docs/DEVELOPMENT.md`**, in plain language for teammates new to Python:
  - setup: venv, install, `.env`, run, test, lint;
  - which files each module owns;
  - **how to replace your stub**, step by step: create the class, match the interface, add it in `dependencies.py`, set `*_IMPL=real`, write tests;
  - how to raise errors, add a dependency, and add a migration (pull `dev` first; how to fix two Alembic heads);
  - how to get a dev token;
  - common errors: Docker not running, port in use, script activation blocked in PowerShell, missing `.env`.
- **`docs/ASSUMPTIONS.md`** with these entries, each with a short decision and why:

| ID | Decision |
|---|---|
| A-01 | Order of precedence: instructor's statements, this file, then the P4 guide. The guide calls itself a proposal based on a 4-page brief we haven't seen. |
| A-02 | Branching: `main` + `dev` + one module branch per member, as in P2 and P3. The guide says to integrate to `main`. |
| A-03 | Separate repo for the Python app. The React chat page and gateway route go in the P3 repo. |
| A-04 | Reuse P3 tokens as they are: issuer `lms-identity`, audience `lms-api`. The guide's example audience is `p4-rag-api`. The gateway handles token revocation, so this API must not be publicly reachable without it. |
| A-05 | No `tenant_id`, because P3 has no tenants. Isolation is by role, visibility and course enrolment. |
| A-06 | Visibility values: `general` (any signed-in user), `course` (enrolled learners, plus trainers and admins), `trainer` (trainers and admins). `learner-private` is rejected; the guide excludes private learner data without approval. **Open:** should trainers see only their own courses? |
| A-07 | PostgreSQL + pgvector for both metadata and vectors. |
| A-08 | Job queue is a Postgres table, not a broker. Our volume is small and it's one less service to run. |
| A-09 | Uploads, status and reindex are ADMIN only. |
| A-10 | Invalid input returns 400, and errors use P3's response body. |
| A-11 | Synchronous Python code. |
| A-12 | Coverage minimum of 80%. The guide sets no number. |
| A-13 | **Open:** LLM and embedding provider, and who supplies the key. |
| A-14 | **Open:** whether a live AWS EKS deployment is required. The guide's header says EKS, but section 2.2 leaves the cloud undecided. |

## Commits

1. `feat: API skeleton with P3 auth, module interfaces, stubs, database and Compose` — after Task 8. Includes this milestone file and the design guide if they're uncommitted.
2. `docs: development guide, assumptions, README and CI` — after Task 10.

If a fix is needed after commit 2, make one `fix: …` commit and say so.

## Acceptance checks

| Check | Expected |
|---|---|
| `ruff check`, `ruff format --check`, `mypy app` | clean |
| `pytest` | passes; report test count and coverage |
| `docker compose up -d --build` from a clean state | db healthy, migrate exits 0, api healthy, worker running |
| `/health` and `/health/ready` | 200; ready gives 503 after `docker compose stop db` |
| `/docs` | loads and shows Authorize |
| `POST /api/v1/ask` without a token | 401 in P3's error shape |
| `POST /api/v1/ask` with a LEARNER token | 200 with stub answer and sources |
| Same, with `abstain` in the question | `grounded: false`, no sources |
| Body with an extra `role` field | 400 |
| Upload with a LEARNER token / ADMIN token | 403 / 202, and then status is `INDEXED` |
| `APP_ENV=production` with stubs on | refuses to start |
| Container user | not root |
| Logs | no tokens or question text |
| `git status` | clean; no `.env`, `.venv/` or `secrets/` committed |

Finish with `docker compose down`. Don't delete volumes that belong to other projects.

## Final report

Keep it short; Albert reads this before pushing.

1. **Check results:** real results for each check. If you didn't run one, say "not run" and why.
2. **Versions used.**
3. **What you built,** and any decisions this file didn't cover.
4. **Interface changes** from Task 4, if any.
5. **Red → green** excerpt for token validation.
6. **Commits:** `git log --oneline`.
7. **PR description** and **merge commit message** (title and description) for merging into `dev`.
8. **Team message** for Discord: pull `dev`, create your module branch, read `docs/DEVELOPMENT.md`, which stub is yours, how to get a dev token.
9. **Explain it simply,** for the presentation: the layers, why interfaces and stubs, how a P3 token is trusted here, and why the access filter is required before searching.
