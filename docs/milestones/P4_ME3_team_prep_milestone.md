# Milestone ME3: Get the Repo Ready for Five People (P4 RAG Assistant, Team 3)

> **For Claude Code.** Read this whole file before changing anything, then the five `P4_TEAM_M*.md` files in `docs/milestones/`, `docs/DEVELOPMENT.md`, `docs/ASSUMPTIONS.md`, `app/dependencies.py`, `app/domain/`, `app/models/tables.py`, `app/main.py`, `app/workers/ingestion_worker.py`, `compose.yml` and the Helm chart's storage values.
>
> Naming: ME0, ME1… are Albert's milestones. M1–M6 are team modules. Albert owns M5.

## Goal

Five teammates start at the same time. Without this step they would all change the same shared files (settings, dependencies, migrations, wiring), and every merge would conflict. ME3 makes those shared changes **once**, so each teammate only touches their own files. No real module logic is built here; every stub stays active.

## Git rules

You make the commits, Albert pushes. Allowed: `git status`, `diff`, `log`, `show`, `add`, `commit`. Never push, pull, merge, rebase, reset, switch branches or rewrite history. You should be on `module/m5-api`, up to date with `dev`. The only uncommitted files allowed are the team kit: `sample_docs/`, `tests/fixtures/documents/`, `evaluation/questions.json` and `docs/milestones/`. Otherwise stop and report.

## Tasks

### 1. Sample documents

- The kit replaces `sample_docs/java-course-guide.md` with ten documents and a `manifest.json`. Delete the old file.
- Course ids are now P3's real UUIDs. Update the stubs, tests, Swagger examples and docs that use `JAVA-FS-01` or `PY-DS-01`:
  - the P3 client stub returns learner1's courses: `00000000-0000-4000-8100-000000000001`, `...002` and `...003`;
  - the sample chunks in the retrieval stub use course 1 and course 4;
  - update `docs/openapi.json` if an example changed, and say so, because P3 has a copy.
- Keep `scripts/ollama_check.py` working: it must read only the `.md` files listed in the manifest.
- **`scripts/load_sample_docs.py`**: uploads every document in the manifest through the API, waits until each one is `INDEXED` or `FAILED`, prints a table, and exits non-zero if one failed or timed out. It takes `--base-url`, and gets an ADMIN token either from the dev key (default) or by logging in to P3 with `--p3-login` (demo admin; ask for the password with a hidden prompt or an environment variable, never as an argument). Running it twice must be harmless.
- A test checks that every manifest entry points to an existing file with valid values, and that every source in `evaluation/questions.json` is in the manifest.
- `.gitattributes`: PDFs are binary, and the files in `tests/fixtures/documents/` must not have their line endings changed.

### 2. Shared settings

Add to `config.py`, `.env.example`, and the Helm ConfigMap and Compose where needed. Validate the values.

| Setting | Default | For |
|---|---|---|
| `STORAGE_DIR` | `storage` (`/app/storage` in containers) | M1 |
| `MAX_PDF_PAGES` | 300 | M1 |
| `EXTRACTION_TIMEOUT_SECONDS` | 60 | M1 |
| `INGESTION_MAX_ATTEMPTS` | 3 | M1 |
| `EMBEDDING_MODEL_VERSION` | `v1.5` | M2, M3 |
| `RETRIEVAL_MIN_SCORE` | 0 (off), range 0–1 | M3 |
| `HISTORY_TURNS` | 3 | M4 |
| `SESSION_TTL_MINUTES` | 60 | M4 |
| `P3_TIMEOUT_SECONDS` | 5 | M6 |
| `ENROLMENT_CACHE_SECONDS` | 30, 0 turns it off | M6 |

### 3. Shared libraries

Add `pypdf`, `beautifulsoup4`, `langchain-text-splitters`, `langchain-core` and `prometheus-client` in one go, and pin them with the documented commands. All security scans must still pass.

### 4. Database

One migration, `0003`:
- `embedding.vector` becomes `vector(768)`. If existing rows have another length, the migration must fail with a clear message and not delete anything. **No vector index:** with a few thousand chunks, exact search is fast and finds every match, while an approximate index combined with access filters can return too few results. Record this as an assumption.
- `ingestion_job`: add `next_attempt_at`, and a check constraint for the statuses `QUEUED`, `PROCESSING`, `DONE` and `FAILED`.
- `conversation`: `id`, `user_id`, `created_at`, `expires_at`; indexes on user and expiry.
- `conversation_turn`: `id`, `conversation_id` (deleted with its conversation), `ordinal`, `question`, `answer`, `created_at`; unique on conversation and ordinal.

Upgrade → downgrade → upgrade must work, with exactly one head.

### 5. Wiring

- Create `Database` before the components, and pass it to `build_components` and to the `_build_...` functions for ingestion, vector store and conversations. The API and the worker each close their own.
- `test_real_without_an_implementation_fails` would make everyone edit the same list. Change it so each setting may either build a real object or fail with the message that names its owner.
- **`app/core/telemetry.py`** with two functions that do nothing yet, already called in the right places: `instrument_app(app)` in `create_app`, and `instrument_components(components)` at the end of `build_components`, returning the components. M6 fills them in.
- **Worker:** add `process_next_job(components, database, settings) -> bool` in `app/workers/ingestion_worker.py`, called by the loop. For now it returns `False` (no job). M1 fills it in, and M6's evaluation calls the same function.

### 6. Contracts to make precise in `interfaces.py`

- `VectorStore.upsert`: one call carries **all** chunks of each document version in it, and replaces what was stored for that version, in one transaction. It writes both the `chunk` and `embedding` rows. The `document` row must already exist. An empty list does nothing. Update the stub to match.
- `VectorStore.search`: only chunks of the version with `is_active`, whatever its status, because a document that is being reindexed stays searchable.
- `ExtractedSection`: `section` is the nearest heading, and `text` doesn't repeat that heading.
- `Chunk.token_count` is an estimate that is meant to be a little too high.

### 7. File storage

`api` and `worker` share a named Compose volume at `/app/storage`, writable by the app's user although the containers are read-only. The Dockerfile creates the folder with the right owner. Check that a file written in the API container can be read in the worker, in Compose and in the Helm chart.

### 8. Docs

Update `DEVELOPMENT.md` (sample documents, the loader, "Replace your stub", what ME3 prepared) and `ASSUMPTIONS.md` (next free numbers).

## Commit

One commit: `feat: prepare shared settings, tables, wiring and sample documents for all modules`. If a fix follows, make one `fix: …` commit.

## Done when

| Check | Expected |
|---|---|
| ruff, mypy, pytest with coverage | pass |
| Migration up, down, up; one head | pass |
| `load_sample_docs.py` against the stubs | all ten `INDEXED` (the stub's answer) |
| `/ask` as LEARNER in Compose, and through P3 with `compose.p3.yml` | still a stub answer |
| `ollama_check.py`, `security-scan.ps1`, `infra-check.ps1` | pass |
| Checks repeated in a **fresh clone** of the commit | pass, so no file is missing because of `.gitignore` |
| `git status` | clean |

## Final report

1. Results of every check. If you didn't run one, say "not run" and why.
2. Any difference between what ME3 built and what the `P4_TEAM_M*.md` files say. **Fix the team file when it is wrong**, and list the change.
3. PR title, description and merge message.
4. A Discord message for the team: ME3 is in `dev`; create your branch from it; your task is in `docs/milestones/P4_TEAM_M<number>...md`; how to start it in Claude Code; push your branch and open a PR into `dev` when done.
