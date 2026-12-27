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
