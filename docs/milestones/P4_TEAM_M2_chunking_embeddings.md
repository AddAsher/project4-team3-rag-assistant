# M2: Chunking and Embeddings (P4 RAG Assistant, Team 3)

> **For Claude Code.** Read this whole file before changing anything. I own module M2.

## Goal

Split extracted text into pieces that are good to search and to cite, and turn them into vectors. Covers P4-F02, P4-F03, PB-03 (the chunking part), PB-04 and part of PB-19.

## Before you start

- **Branch:** `module/m2-chunking`, created from the newest `dev` **after ME3 is merged**. Check with `git branch --show-current` and `git status`. Nothing should be uncommitted. Otherwise stop and tell me.
- **Read first:** `docs/DEVELOPMENT.md`, `docs/ASSUMPTIONS.md`, `app/domain/interfaces.py`, `app/domain/types.py`, `app/dependencies.py`, `app/stubs/` and `sample_docs/README.md`. Also "Use the models" in `DEVELOPMENT.md`, `app/integrations/ollama.py`, and section 4.4 of the guide.
- Where this file and the code disagree about what exists, **follow the code** and mention it in the report.

## Rules

1. **Commits:** you make them, I push. Allowed: `git status`, `diff`, `log`, `show`, `add`, `commit`. Never `push`, `pull`, `merge`, `rebase`, `reset`, `stash`, `restore`, switch branches or rewrite history.
2. **Change only your module's files:** `app/services/chunking.py`, `app/services/embeddings.py`, `scripts/preview_chunks.py`, your own `_build_...` functions in `app/dependencies.py`, your own tests, and your own section in the docs.
3. **Don't change** `domain/`, `models/`, `migrations/`, `core/config.py`, `pyproject.toml` or the requirements files. ME3 already added what you need. If something is missing, stop and tell me, so I can ask M5.
4. **Keep the stubs**, and leave every `*_IMPL` default on `stub`. M5 switches them on during integration.
5. **Never log** questions, answers, document text, file names, tokens or passwords.
6. Write tests first for the main behaviour. Unit tests must run without Docker, Ollama or P3.
7. Windows PowerShell commands. Don't delete volumes, containers or databases that you didn't create.

## Tasks

### 1. `Chunker`

- Use LangChain's `RecursiveCharacterTextSplitter` with `CHUNK_SIZE` and `CHUNK_OVERLAP`, counted in **characters**.
- Split each section on its own, so a chunk never crosses a page or a heading and its citation is always right.
- **Put the heading in front of the text** when a section has one, on its own line. A chunk that only says "The pass mark is 70%" is hard to find without its heading. The heading counts towards the chunk size.
- Also give the chunk the document's title context: put the file name without its extension, with spaces for dashes, on the first line. Many course guides have the same headings, such as "Assessment", and this tells them apart.
- Skip empty pieces. `ordinal` counts from 0 through the whole document.
- **Ids are stable:** `<document id>-v<version>-c<ordinal, 4 digits>`. The same input and settings always give the same ids and text.
- `content_hash` is the SHA-256 of the chunk text. `token_count` is the number of characters divided by 3, rounded up. It is meant to be a little too high.

### 2. `EmbeddingProvider`

- Use `build_embeddings(settings)`. Create it once.
- `model`, `model_version` and `dimension` come from the settings.
- `embed_documents` sends groups of at most 32, keeps the order, and returns an empty list for no texts.
- Check that every vector has only finite numbers and isn't all zeros; otherwise raise `ServiceUnavailableError`.
- Let the errors from the factory through. Don't retry here, because M1's worker does that.

### 3. `scripts/preview_chunks.py`

Shows how a document is split: number of chunks, shortest, average and longest, and the first characters of each. It reads a file through the configured `TextExtractor`, or simply splits Markdown at headings when that is still a stub. `--compare` prints one table for three settings: 500/75, 900/150 and 1400/200. M6 measures later which one answers best.

## Test with

All files in `sample_docs/`, plus: a section shorter and much longer than the chunk size, text without spaces, emoji and accents, a heading longer than the chunk size, no sections. Check that all the text of a section can be found again in its chunks.

For embeddings, use a fake in unit tests. Add one test that is skipped when Ollama isn't running: "How late can I hand in my work?" must be closer to the late submission text than to the text about certificates.

## Done when

- With `CHUNKING_IMPL=real` and `EMBEDDING_IMPL=real`, the API starts, and the Ollama test passes on my machine.
- `preview_chunks.py --compare` works for the sample documents. Put its table in the report.

## Finish

Run `ruff check .`, `ruff format --check .`, `mypy app` and `pytest --cov`. Then make **one commit**: `feat(chunking): recursive chunker and Ollama embeddings`.

**Final report** (short):
1. Result of every check above and in "Done when". If you didn't run one, say "not run" and why.
2. Decisions this file didn't cover, and anything another module must know.
3. PR title, description and merge message for a PR into `dev`.
4. **Demo:** run `preview_chunks.py` on one document and show how one page becomes chunks with a heading and a stable id.
5. **Explain it simply:** what my module does, how it works, and three questions the instructor may ask, with short answers.
