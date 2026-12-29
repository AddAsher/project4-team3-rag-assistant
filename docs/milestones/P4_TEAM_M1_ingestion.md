# M1: Document Ingestion (P4 RAG Assistant, Team 3)

> **For Claude Code.** Read this whole file before changing anything. I own module M1.

## Goal

An admin uploads a PDF, Markdown, text or HTML file. It is checked and stored, and the worker turns it into searchable text. Covers P4-F01, PB-01 and PB-02.

## Before you start

- **Branch:** `module/m1-ingestion`, created from the newest `dev` **after ME3 is merged**. Check with `git branch --show-current` and `git status`. Nothing should be uncommitted. Otherwise stop and tell me.
- **Read first:** `docs/DEVELOPMENT.md`, `docs/ASSUMPTIONS.md`, `app/domain/interfaces.py`, `app/domain/types.py`, `app/dependencies.py`, `app/stubs/` and `sample_docs/README.md`. Also sections 3.2, 4.3, 4.5 and 6.3 of the guide.
- Where this file and the code disagree about what exists, **follow the code** and mention it in the report.

## Rules

1. **Commits:** you make them, I push. Allowed: `git status`, `diff`, `log`, `show`, `add`, `commit`. Never `push`, `pull`, `merge`, `rebase`, `reset`, `stash`, `restore`, switch branches or rewrite history.
2. **Change only your module's files:** `app/services/ingestion.py`, `app/services/extraction.py`, `app/repositories/documents.py`, `app/workers/ingestion_worker.py`, your own `_build_...` functions in `app/dependencies.py`, your own tests, and your own section in the docs.
3. **Don't change** `domain/`, `models/`, `migrations/`, `core/config.py`, `pyproject.toml` or the requirements files. ME3 already added what you need. If something is missing, stop and tell me, so I can ask M5.
4. **Keep the stubs**, and leave every `*_IMPL` default on `stub`. M5 switches them on during integration.
5. **Never log** questions, answers, document text, file names, tokens or passwords.
6. Write tests first for the main behaviour. Unit tests must run without Docker, Ollama or P3.
7. Windows PowerShell commands. Don't delete volumes, containers or databases that you didn't create.

## Tasks

### 1. Upload: `IngestionService.submit`

- Read the file in pieces and stop as soon as it passes `MAX_UPLOAD_MB` → `FileTooLargeError`. The gateway's own check can be bypassed.
- **Detect the format from the content and the extension together.** PDF starts with `%PDF-`. The others must be valid UTF-8 without NUL characters, ending in `.md`, `.txt`, `.html` or `.htm`. If they don't agree → `UnsupportedFileError`. An empty file → `ValidationFailedError`.
- Clean the file name for display: no folders, no control characters, at most 200 characters. Never use it as a path.
- Store the file under `STORAGE_DIR` with a generated name (`<document id>/v<version>`). Write to a temporary file and then rename it. Remove it if saving to the database fails.
- Document ids use only letters, digits and `-`.
- **Same document** means the same file name and course. Handle two uploads at the same moment with a database lock.
  - Same checksum and visibility as the newest version, and that one didn't fail → return its status, with no new job.
  - Otherwise create the next version: the larger of the form's `source_version` and the newest version + 1.
- Return quickly with `QUEUED`. Extraction happens in the worker.

### 2. Extraction: `TextExtractor`

| Format | How |
|---|---|
| PDF | pypdf, one section per page with its page number. At most `MAX_PDF_PAGES`. Password-protected or broken → `UnsupportedFileError` |
| Markdown | split at headings, but not at `#` inside code blocks; keep tables and lists as text |
| Text | one section; fix line endings |
| HTML | BeautifulSoup. Drop `script`, `style`, `nav`, `footer`, `iframe`, `noscript`, comments and hidden elements. Split at headings. Keep each table row on one line, with its column names |

Run PDF extraction in a separate process with `EXTRACTION_TIMEOUT_SECONDS`, so a bad file can't block the worker.

### 3. Worker: `process_next_job`

1. Take the oldest job that is due with `FOR UPDATE SKIP LOCKED`, mark it `PROCESSING` and count the attempt, in a short transaction. Don't hold a transaction during extraction or embedding.
2. Extract → `chunker.chunk` → `embeddings.embed_documents` in groups of 32 → `vector_store.upsert` **once** with all chunks. Call `beat()` between steps and groups.
3. In one transaction: make this version active, the old one inactive, status `INDEXED`, job `DONE`. If a newer version is already active, don't replace it.
4. Then remove the old version's chunks with `vector_store.delete_document`.

- `ServiceUnavailableError` → try again later, up to `INGESTION_MAX_ATTEMPTS`, waiting longer each time.
- Any other error → `FAILED` with a short code, such as `NO_TEXT` or `UNREADABLE_FILE`, never the error text. The old version stays searchable.
- A job left in `PROCESSING` by a crashed worker is picked up again after five minutes without an update. A long job must keep its row updated, so it isn't taken twice.
- One bad job must never stop the worker.

### 4. Status and reindex

- `get_status`: newest version, with the number of stored chunks.
- `request_reindex`: all or nothing, as the interface says. The document stays active while it is reindexed. Don't queue a second job if one is already waiting.

## Test with

`sample_docs/` and every file in `tests/fixtures/documents/` (its README lists the expected results). Also: oversized file, `../` in a file name, duplicate, changed content, two uploads at once, a worker killed halfway, embedding down and then back, reindex with one unknown id.

Until M2 and M3 are merged, their stubs are enough: the job runs to the end, and `chunk_count` may be 0 because the stub store writes nothing to the database.

## Done when

- With `INGESTION_IMPL=real` in Compose, `python -m scripts.load_sample_docs` ends with ten `INDEXED` documents, and running it again creates no new versions.
- None of the difficult files causes a 500 or stops the worker.

## Finish

Run `ruff check .`, `ruff format --check .`, `mypy app` and `pytest --cov`. Then make **one commit**: `feat(ingestion): upload, extraction and worker with versions and retries`.

**Final report** (short):
1. Result of every check above and in "Done when". If you didn't run one, say "not run" and why.
2. Decisions this file didn't cover, and anything another module must know.
3. PR title, description and merge message for a PR into `dev`.
4. **Demo:** upload a PDF in Swagger, show the status change, then upload the same file again to show that it is recognised.
5. **Explain it simply:** what my module does, how it works, and three questions the instructor may ask, with short answers.

## M1 implementation report

Implemented upload validation and atomic original-file storage, duplicate recognition, versioned
jobs, PDF/Markdown/text/HTML extraction, status and atomic reindexing, and worker processing with
retries and crash recovery. Both M1 factories select the real classes when requested. The stubs
and all checked-in implementation defaults remain unchanged.

### Verification

- Environment: existing Python 3.12.10 virtual environment; installed `requirements-dev.txt`;
  `pip check` passed. Created ignored `.env` and development signing keys locally.
- Baseline before implementation: 231 passed, 1 skipped, 16 database tests deselected;
  coverage 97.70%. Ollama was unavailable for the optional live check.
- Final `ruff check .`: passed.
- Final `ruff format --check .`: passed (75 files).
- Final `mypy app`: passed (43 source files).
- Full `pytest --cov --cov-fail-under=95` against isolated Postgres: 304 passed, 1 skipped;
  coverage **97.51%**, exceeding the requested 95% target.
  The optional live Ollama test skipped because `nomic-embed-text` was not installed.
  Coverage starts before application imports. Additional tests exercise heartbeat renewal during
  extraction, lost leases, exhausted attempts, dependency failures and safe error reporting.
- Compose with real M1 and M2/M3 stubs: sample loader completed with **10/10 INDEXED**.
  Repeating the loader returned the same ten ids, all version 1. SQL confirmed ten document
  versions and ten completed jobs after both runs. Zero stored chunks is expected with M3's stub.
- Tests include every difficult fixture, oversized uploads, safe display names, failed-save
  cleanup, changed content and visibility, concurrent uploads, locked queue rows, out-of-order
  completion, stale leases, embedding outage/recovery, atomic reindex, PDF page limits and timeout.
  Crash recovery was tested by aging a processing lease; an actual worker process kill was not run.
- Manual Swagger demo: not run; PDF uploads and final statuses passed through the sample loader.
  The steps below are ready for the live presentation.

### Decisions and integration notes

- The existing code supplies the required settings, tables and interfaces; no shared schema or
  dependency changes were needed. The guide's object storage means the shared local storage
  directory in this implementation (A-36); malware scanning is not provided by the shared code.
- Transaction advisory locks serialize the sanitized display name/course pair, including the
  first upload, and document activation/reindex operations. Generated UUID-based ids are used
  only for storage keys. Long display names retain their extension within the 200-character limit.
- Duplicate matching follows the milestone: newest checksum and visibility under the same
  name/course, unless failed. Changing only `source_type` or the requested version does not queue
  another job. A visibility change creates a new version.
- PDF parsing runs in a spawned process that is terminated at timeout. HTML hidden-element
  removal covers explicit hidden attributes, inline styles and `aria-hidden`; external CSS is
  neither loaded nor interpreted.
- A separate heartbeat session renews the job every 15 seconds during slow steps. Attempt
  numbers fence stale completion/failure updates. Recoverable failures back off 30, 60, ... seconds
  with a one-hour cap. Extraction and embedding run outside queue transactions.
- Failed reindexing preserves `is_active`. Retrieval must continue to filter by `is_active`
  regardless of status, as the VectorStore contract specifies. M3 receives one upsert per version.
- Cleanup failure after activation leaves inactive chunks and a safe warning; it never reverses
  successful activation. A crash between filesystem rename and database commit can leave an
  unreferenced original; automatic orphan retention/cleanup is outside this milestone.
- Docker Desktop was initially stopped. Port 5433 was occupied, so verification used the isolated
  Compose project `p4-m1-ingestion`, database port 55433 and API port 58000. The ignored override
  `.venv/m1-compose.yml` enables only real ingestion. Existing services were not stopped.

### PR into `dev`

**Title:** `feat(ingestion): upload, extraction and worker with versions and retries`

**Description:** Admin uploads now store validated originals and queue versioned ingestion jobs.
The worker extracts citation metadata, batches embeddings, atomically activates indexed versions,
and retries dependency outages while preserving the previous searchable version. Duplicate
uploads reuse the newest matching version; reindexing is atomic and keeps active content visible.
Defaults remain on stubs for integration by M5. Validation: Ruff, formatting and mypy passed;
304 tests passed, one optional Ollama test skipped, 97.51% coverage; two Compose sample-loader
runs produced ten indexed documents with no extra versions or jobs.

**Merge message:** `feat(ingestion): upload, extraction and worker with versions and retries`

### Swagger presentation steps

1. Open `http://localhost:58000/docs` for the isolated running stack. Generate a local ADMIN token
   with `.\.venv\Scripts\python.exe scripts\dev_token.py --role ADMIN`, then click **Authorize**.
2. Expand `POST /api/v1/documents` and click **Try it out**. Choose
   `sample_docs/java-fundamentals-guide.pdf`, source type `course_material`, visibility `general`,
   no course id, and source version 1. Execute. This scope differs from the seeded course document,
   so the first presentation upload creates a new document and returns `QUEUED`.
3. Copy its id into `GET /api/v1/documents/{id}` and execute until it reports `INDEXED`.
4. Repeat the identical POST. It returns the same id/version and `INDEXED`, with no new job.
   With M3 still stubbed, `chunk_count` is zero.

### Simple explanation and instructor questions

M1 is the document intake desk. It checks an uploaded file, stores the original safely and gives
the admin an id immediately. The worker reads the queued file, extracts its text and headings or
pages, asks M2 to split and embed it, and asks M3 to store the results. It makes the new version
searchable only after every step succeeds.

- **Why use a worker?** Extraction and model calls can take time. Uploads return promptly and a
  failing document cannot stop other jobs.
- **What happens if the same file is uploaded twice?** The name/course lock and checksum detect
  the duplicate. The caller receives the existing version without another embedding job.
- **What if an update fails or a worker crashes?** The old active version remains searchable.
  Dependency outages retry with increasing delays; a job with no heartbeat for five minutes can
  be reclaimed, and a stale attempt cannot mark the new attempt complete.

### Sync with the team's M2 merge

Merged local `dev` at `3bd4b0f` into `module/m1-ingestion`, preserving ingestion commit
`0edfdb8`. The shared dependency wiring merged automatically with no conflicts. Ruff and format
checks passed (81 files), and mypy passed (45 source files). The combined full suite passed with
**373 passed, 2 skipped and 97.59% coverage**, using the 95% coverage gate. Both skips require the
uninstalled `nomic-embed-text` model. A separate check confirmed M1 extraction and M2's real chunker
work together for sample PDF, HTML and Markdown documents (17 chunks total, embeddings stubbed).
No implementation defaults were changed and nothing was pushed.

### PR code-security correction

CI's code-security scan flagged four production `assert` statements in the document repository.
Replaced them with explicit missing-record checks that raise `ServiceUnavailableError`, so the
guards remain active under optimized Python and cannot expose record details. Four regression
cases verify safe errors and transaction rollback for missing job/document records.

The exact CI command, `./scripts/security-scan.ps1 -Scan code`, now passes. Ruff lint, formatting
and mypy pass. The full Postgres regression suite passes with **377 passed, 2 skipped and 97.61%
coverage** under the 95% gate. Both skips still require the uninstalled embedding model.
