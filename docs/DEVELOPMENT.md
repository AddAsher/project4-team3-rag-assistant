# Development guide

For everyone on the team, also if Python is new to you. All commands are for Windows PowerShell,
run from the project folder.

- [Set up](#set-up)
- [Ollama](#ollama)
- [Run](#run)
- [Get a token](#get-a-token)
- [Sample documents](#sample-documents)
- [Test and lint](#test-and-lint)
- [Who owns what](#who-owns-what)
- [What is ready for your module](#what-is-ready-for-your-module)
- [Replace your stub](#replace-your-stub)
- [Use the models (M2 and M4)](#use-the-models-m2-and-m4)
- [Look at the chunks (M2)](#look-at-the-chunks-m2)
- [See your module in the chat page](#see-your-module-in-the-chat-page)
- [Change the API](#change-the-api)
- [Raise errors](#raise-errors)
- [Logging rules](#logging-rules)
- [Audit log](#audit-log)
- [Add a dependency](#add-a-dependency)
- [When a security scan fails](#when-a-security-scan-fails)
- [Add a migration](#add-a-migration)
- [Common errors](#common-errors)

## Set up

You need Git, Python 3.12 or newer, and Docker Desktop.

```powershell
git switch dev
git pull
git switch -c module/m1-ingestion
```

Use your own module in the branch name. Then create a virtual environment: a private folder with
this project's libraries, so they don't mix with other projects.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Your prompt now starts with `(.venv)`. Run the `Activate.ps1` line again in every new terminal.
`.env` holds your local settings and is never committed.

In PyCharm or VS Code, choose `.venv\Scripts\python.exe` as the interpreter.

Docker and CI use Python 3.12. With a newer version on your machine, avoid newer syntax; `ruff` and
`mypy` are set to 3.12 and catch most of it.

## Ollama

The language model and the embedding model run on your own machine, in Ollama. You need no API key.
The stubs don't use it, so only M2, M4 and people who test their work need this now.

1. Install Ollama from <https://ollama.com/download> and start it.
2. Download both models (about 2.3 GB):

   ```powershell
   ollama pull llama3.2:3b
   ```

   ```powershell
   ollama pull nomic-embed-text
   ```

3. Get the new settings: copy the block that starts with `LLM_PROVIDER` from `.env.example` to your
   `.env`. Without it, the same values are used.
4. Run the check. It also measures how fast your machine answers:

   ```powershell
   python -m scripts.ollama_check
   ```

Containers reach Ollama through `host.docker.internal`. Don't make Ollama listen on all network
interfaces (`OLLAMA_HOST=0.0.0.0`): it has no login, so everyone on your network could use it.

## Run

Everything in Docker:

```powershell
docker compose up -d --build --wait api worker
```

Or only the database in Docker and the API on your machine, which restarts when you save a file:

```powershell
docker compose up -d --wait db
alembic upgrade head
uvicorn --factory app.main:create_app --reload
```

Use one or the other, because both need port 8000. The API is at <http://localhost:8000/docs>.

| What | Command |
|---|---|
| See logs | `docker compose logs -f api` |
| Stop | `docker compose down` |
| Stop and **delete your local database and uploaded files** | `docker compose down -v` |

## Get a token

```powershell
python scripts\dev_token.py --role LEARNER
```

The roles are `LEARNER`, `TRAINER` and `ADMIN`, and a token lasts one hour. In Swagger, click
**Authorize** and paste it without the word `Bearer`.

The first run creates a key pair in `secrets/dev/`, on your machine only. The API trusts it because
`.env` has `JWKS_FILE=secrets/dev/jwks.json`. To use tokens from a running P3 instead, make that
line empty (`JWKS_FILE=`) and restart the API.

## Sample documents

`sample_docs/` holds ten made-up documents. `manifest.json` says how each one is uploaded, and the
[README](../sample_docs/README.md) who may see it. The course ids are those of P3's demo data. With the
API running, upload them all:

```powershell
python -m scripts.load_sample_docs
```

It waits until every document is `INDEXED` or `FAILED` and shows a table. You can run it again at any
time. While ingestion is a stub, every document gets `INDEXED` without being read.

If the API accepts only real P3 tokens (Compose with `compose.p3.yml`, or Kubernetes), sign in to P3.
The script asks for the password of `admin1@lms.test`, which is in P3's `docs/SEED_USERS.md`:

```powershell
python -m scripts.load_sample_docs --p3-login
```

`tests/fixtures/documents/` holds difficult files, such as a broken PDF, for tests only.

## Test and lint

Start the database first, because some tests need it. They use their own database (`p4rag_test`) and
don't touch your local data.

```powershell
docker compose up -d --wait db
pytest --cov
```

Before you push, run what CI runs:

```powershell
ruff check .
ruff format .
mypy app
pytest --cov
```

If you changed the Helm chart or Terraform, also run `.\scripts\infra-check.ps1` (needs Docker).

- `ruff check . --fix` repairs most lint messages by itself. `mypy` checks the types.
- Without Docker: `pytest -m "not integration"`.
- Only one file or name: `pytest tests/unit/test_stubs.py` or `pytest -k abstain`.

CI fails when coverage drops below 80%.

## Who owns what

| Module | Files |
|---|---|
| M1 | `services/ingestion.py`, `services/extraction.py`, `repositories/documents.py`, `workers/` |
| M2 | `services/chunking.py`, `services/embeddings.py` |
| M3 | `services/retrieval.py`, `services/policy.py`, `repositories/vector_store.py` |
| M4 | `services/rag.py`, `services/citations.py`, `services/conversation.py` |
| M5 | `api/`, `core/`, `schemas/`, `dependencies.py`, `main.py` |
| M6 | `integrations/p3_client.py`, `evaluation/`, `core/telemetry.py` |

All of these are in `app/`, except `evaluation/`. The interfaces and settings for each file are in
[`app/services/README.md`](../app/services/README.md).

`domain/`, `models/` and `migrations/` are shared. Tell the team before you change them.

## What is ready for your module

These shared parts exist already, so that five people don't change the same files. If something is
missing, ask M5.

| For | Ready |
|---|---|
| all | settings in `core/config.py`, libraries, tables, and the `_build_...` functions |
| M1 | `STORAGE_DIR` (one folder for the API and the worker), `ingestion_job.next_attempt_at`, `JobState`, and `process_next_job` in the worker, which the loop already calls |
| M2, M3 | `embedding.vector` holds exactly 768 numbers. There is no vector index on purpose (A-34) |
| M4 | the tables `conversation` and `conversation_turn` (`ConversationRow`, `ConversationTurnRow`) |
| M6 | `core/telemetry.py`: two empty functions that are already called |
| scripts of M3, M4 and M6 | `build_components(settings, database, p3=...)` takes your own object in place of P3, for example with a fixed list of courses. Close the `Database` yourself |

## Replace your stub

The rest of the app only knows the **interface** in `app/domain/interfaces.py`, not your class. That
is why you can swap a stub for the real thing without changing anyone else's code. This example is
for M2's chunker.

**1. Read your interface.** Its docstring says what each method must do and which errors to raise.

**2. Create your class** in your file, with the same method names, parameters and return types. You
don't need to inherit from anything.

```python
# app/services/chunking.py
from app.domain.types import Chunk, DocumentRef, ExtractedSection


class RecursiveChunker:
    def __init__(self, chunk_size: int, chunk_overlap: int) -> None:
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap

    def chunk(self, document: DocumentRef, sections: list[ExtractedSection]) -> list[Chunk]:
        ...  # your code
```

**3. Add it in `app/dependencies.py`.** Find the function for your interface and replace the `raise`:

```python
def _build_chunker(settings: Settings) -> Chunker:
    if settings.chunking_impl is Impl.REAL:
        return RecursiveChunker(settings.chunk_size, settings.chunk_overlap)
    return StubChunker()
```

`mypy app` now tells you if your class doesn't match the interface.

If you need the database: the `_build_...` functions for ingestion, the vector store and conversations
already get it as `database`. Pass it to your class, open a session with `database.new_session()`, and
never close the `Database` itself. The API and the worker each do that.

**4. Switch it on** in your `.env`, then restart the API:

```
CHUNKING_IMPL=real
```

**5. Write tests** in `tests/unit/`. `tests/unit/test_wiring.py` already checks that your setting gives
a real object, so your constructor must not connect to anything yet. To test a route with your own
object, use FastAPI's `app.dependency_overrides`; `tests/integration/test_api.py` has an example.

Good to know:

- One object serves all requests at the same time. Don't keep data about a request in `self`.
- Write normal `def` functions, not `async def`.
- Leave the stub in place, because others still use it.
- With `APP_ENV=staging` or `production` the app refuses to start while any stub is active.

**M3:** the access filter must be part of the SQL query, and `AccessFilter()` must return nothing.
`StubVectorStore` and `AccessFilter.allows` show the expected behaviour. The stub embeddings have the
right size for your table, but are stored under the model `stub-embedding`. Your search looks only for
`EMBEDDING_MODEL`, so it finds them only after `EMBEDDING_IMPL=real` and indexing again.

**M1:** `upload.content` is an open file that closes when the request ends, so store it inside
`submit()`. Read it in pieces and stop at `MAX_UPLOAD_MB`.

## Use the models (M2 and M4)

`app/integrations/ollama.py` gives you a ready LangChain object. Create it once in your `__init__`,
not for every request.

**M2, embeddings:**

```python
from app.integrations.ollama import build_embeddings

embeddings = build_embeddings(settings)
vectors = embeddings.embed_documents(["Late work loses 10%.", "Each quiz has one retake."])
vector = embeddings.embed_query("How late can I hand in my work?")
```

- Pass plain text. The model expects `search_document: ` or `search_query: ` in front of it, and the
  factory adds that.
- Use `embed_query` for questions and `embed_documents` for chunks. Mixing them up gives worse
  results without an error.
- **Changing the embedding model means indexing every document again.** Vectors of two models can't
  be compared, even when they have the same length.

**M4, chat model:**

```python
from langchain_core.messages import HumanMessage, SystemMessage

from app.integrations.ollama import build_chat_model

model = build_chat_model(settings)
answer = model.invoke([SystemMessage(rules), HumanMessage(evidence_and_question)])
text = answer.text
prompt_tokens = answer.usage_metadata["input_tokens"]
```

- The prompt and the answer share `LLM_CONTEXT_TOKENS`. Ollama **silently cuts** a prompt that is too
  long, so limit the history and the number of chunks. If `prompt_tokens` is close to the limit, part
  of the evidence was probably lost.
- The timeout covers the whole answer. `stream()` works, but gives the answer in one piece.

If Ollama is stopped, too slow or misses a model, both raise `ServiceUnavailableError`, which becomes
a 503. The log says what to do. You don't need to catch anything.

## Look at the chunks (M2)

This shows how a document is split, with the id, page, length and first words of each chunk. It needs
no database and no Ollama:

```powershell
python -m scripts.preview_chunks sample_docs\learning-policy.md
```

Without a file it takes all sample documents. `--compare` shows one table for the settings 500/75,
900/150 and 1400/200 (`CHUNK_SIZE`/`CHUNK_OVERLAP`).

- Every chunk starts with the document's title (its file name) and the heading, each on its own line.
  Both count towards `CHUNK_SIZE`. In the text each is cut at a quarter of that size; `Chunk.section`
  always has the whole heading.
- After changing `CHUNK_SIZE` or `CHUNK_OVERLAP`, index every document again.

## See your module in the chat page

1. Set your module to `real` in `.env`, for example `CHUNKING_IMPL=real`.
2. Start P3 and then P4 as in the README under [Run with the LMS](../README.md#run-with-the-lms).
   After every code or `.env` change, run the P4 command again; it rebuilds the image.
3. Ask a question on the **Knowledge Assistant** page. Text marked `[STUB]` still comes from a stub, so
   it disappears only when M4's part is real.

If something fails, look at the API's log:

```powershell
docker compose -f compose.yml -f compose.p3.yml logs -f api
```

In this mode the database isn't published on your machine, because P3's database may use the same
port. To run `pytest`, stop P4 and start it the normal way.

## Change the API

When you change a route or a schema, `tests/unit/test_openapi_contract.py` fails until you update the
contract:

```powershell
python -m scripts.export_openapi
```

The chat page uses a copy in the P3 repo, so tell M5. M5 updates it with
`--yaml ..\project3-team3-lms-microservices\contracts\openapi\rag-assistant.yaml` and runs
`npm run gen:api` there.

## Raise errors

Raise an error from `app/core/errors.py` anywhere in your code. It becomes the right status and P3's
JSON body.

```python
from app.core.errors import NotFoundError

raise NotFoundError("This document does not exist")
```

| Error | Status |
|---|---|
| `ValidationFailedError` | 400 |
| `ForbiddenError` | 403 |
| `NotFoundError` | 404 |
| `FileTooLargeError` | 413 |
| `UnsupportedFileError` | 415 |
| `RateLimitedError(retry_after_seconds=30)` | 429 |
| `ServiceUnavailableError` | 503 |

Users see the message, so keep SQL, class names, file paths and submitted text out of it. Any other
exception becomes a 500 with a general message.

## Logging rules

```python
import logging

logger = logging.getLogger(__name__)
logger.info("Indexed document %s", document_id)
```

**Never log** tokens, keys, questions, answers or document text. For an exception, use
`logger.error("...", exc_info=True)`: our formatter writes its type and position but leaves out its
message, which may contain user input. For the same reason, don't put `str(exc)` in a log message.

## Audit log

The table `audit_event` records who managed documents and who was refused. This shows the last 20
events:

```powershell
docker compose exec db psql -U p4app -d p4rag -c "SELECT occurred_at::timestamp(0), action, resource_id, outcome, error_code, actor_roles, actor_id, correlation_id FROM audit_event ORDER BY occurred_at DESC LIMIT 20"
```

| Action | When |
|---|---|
| `document.upload` | always: `SUCCESS`, `DENIED` (403) or `FAILED` (any other error) |
| `document.reindex` | always, one event per document |
| `document.status` | only when refused |
| `ask` | only when refused; the resource is the course, and the question is never stored |

- `correlation_id` is the request id, so you can find the same request in the logs.
- A request without a valid token has no known user, so it is only in the logs. The same goes for a
  request whose body can't be read at all, because the token is checked after that.
- A request that the **P3 gateway** refuses never reaches this API. Look for it in the gateway's logs.
- If the event can't be saved, the request still works and the log shows `AUDIT_WRITE_FAILED`.
- The routes do this by themselves. A new route in one of those files needs a rule in
  `app/api/audit.py`; the app doesn't start without it.

## Add a dependency

1. Add the package name to `dependencies` in `pyproject.toml` (or to `dev` for a test tool).
2. Update the pinned files. Run both commands, in this order:

   ```powershell
   python -m pip install uv
   uv pip compile --universal --python-version 3.12 pyproject.toml -o requirements.txt
   uv pip compile --universal --python-version 3.12 --extra dev -c requirements.txt pyproject.toml -o requirements-dev.txt
   ```

   `--universal` matters: without it, a file made on Windows leaves out packages that Linux needs in
   Docker.
3. Run `python -m pip install -r requirements-dev.txt` and commit all three files.

Never edit the `requirements` files by hand. If they conflict in a merge, fix `pyproject.toml` and
run the commands again.

## When a security scan fails

CI scans every pull request, and once a week also without a change, because new vulnerabilities keep
being found. Run the same scans on your machine (Docker must be running):

```powershell
.\scripts\security-scan.ps1
```

Or only the one that failed, for example `-Scan dependencies`. HIGH and CRITICAL findings with a fix
make it fail; the rest is only shown. It isn't always your change that caused it.

| Scan | What to do |
|---|---|
| `secrets` | **The secret is public now, so replace it at the provider first** and tell the team. Removing it in a new commit isn't enough, because it stays in the history. |
| `dependencies` | Update the package: run the first command under [Add a dependency](#add-a-dependency) with `--upgrade-package <name>`, then the second one the same way. Install, run the tests and commit. |
| `code` | Change the code. The message links to an explanation of the rule. |
| `image` | For a Python package, see `dependencies`. For a system package, update the base image: `docker pull python:3.12-slim`, then `docker image inspect python:3.12-slim --format "{{index .RepoDigests 0}}"`, and put the new digest in the `Dockerfile`. |
| `config` | Change the Dockerfile, chart or Terraform file named in the finding. |

Ignore a finding only when it is proven wrong, in `.trivyignore.yaml`, with the reason and an end date.
Ask M5 first.

## Add a migration

A migration is a file that changes the database tables, so everyone gets the same ones.

1. Get the newest `dev` first. This avoids most problems:

   ```powershell
   git pull origin dev
   alembic upgrade head
   ```

2. Change the classes in `app/models/tables.py`.
3. Create the migration, then **read the file** in `migrations/versions/` and correct it. Alembic
   doesn't notice everything, such as renamed columns or changed check constraints.
   For a vector column, add `from pgvector.sqlalchemy import Vector` and use `Vector(...)`, as in
   `0001_initial_tables.py`. `ruff check . --fix` removes imports you don't need.

   ```powershell
   alembic revision --autogenerate -m "add conversation table"
   ```

4. Try it in both directions, then run the tests:

   ```powershell
   alembic upgrade head
   alembic downgrade -1
   alembic upgrade head
   pytest -m integration
   ```

Never change a migration that is already in `dev`. Add a new one.

**"Multiple head revisions"** means that two people added a migration after the same one. If yours
isn't in `dev` yet, run `alembic heads`, open your file, and set `down_revision` (and the `Revises:`
line) to the other head's id. Before that, undo yours locally with `alembic downgrade` to the id that
both started from. If both are already in `dev`, run `alembic merge heads -m "merge heads"` and commit
the new file.

## Common errors

| What you see | What to do |
|---|---|
| `error during connect` or `cannot connect to the Docker daemon` | Start Docker Desktop and wait until it says it's running. |
| `port is already allocated` or `address already in use` | Something else uses port 8000 or 5433. For 8000, stop the API you started another way. For 5433, `docker ps` shows other containers; stop the one that uses it. |
| `running scripts is disabled on this system` | Run `Set-ExecutionPolicy -Scope Process RemoteSigned` and activate again. It applies to this terminal only. Or skip activation and use `.\.venv\Scripts\python.exe -m pytest`. |
| `Python was not found` | Use `py` instead of `python` until `.venv` is active. |
| `database_url Field required`, `env file ... .env not found` or `Copy .env.example to .env first` | Run `Copy-Item .env.example .env`. |
| `password authentication failed for user "p4app"` | The password in `DATABASE_URL` must equal `P4_DB_PASSWORD`. Postgres keeps the password from its first start, so after changing it you need `docker compose down -v`, which **deletes your local database**. |
| A setting in `.env` has no effect | A variable with the same name in Windows wins over `.env`. Check with `Get-ChildItem Env:`. Also restart the API after a change. |
| `network lms-net declared as external, but could not be found` | Start P3 first. |
| 503, and the log says `Ollama can't be reached` | Start the Ollama app, then run `python -m scripts.ollama_check`. |
| 503, and the log says `ollama pull ...` | Run that command once. |
| 401 `INVALID_TOKEN` | The token is older than one hour, or was pasted with `Bearer` in front. Get a new one. |
| 503 from `/api/v1/...` with a dev token | The API can't find the key. Run `dev_token.py` once, check `JWKS_FILE` in `.env`, wait five seconds and try again. |
| `rows in the table embedding hold vectors that don't have 768 numbers` | Your local database has vectors of another model. The migration changed nothing. If you don't need your local data, run `docker compose down -v` and start again. |
| `CHUNKING_IMPL=real, but M2 has not added...` | That module has no real class yet. Set it back to `stub`. |
