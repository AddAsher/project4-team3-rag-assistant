# M3: Retrieval and Access Filters (P4 RAG Assistant, Team 3)

> **For Claude Code.** Read this whole file before changing anything. I own module M3.

## Goal

Find the chunks that best match a question, and **only** from documents the user is allowed to see. The access filter is part of the database query, so forbidden text is never read. Covers P4-F04, P4-F11, PB-05 and PB-12.

## Before you start

- **Branch:** `module/m3-retrieval`, created from the newest `dev` **after ME3 is merged**. Check with `git branch --show-current` and `git status`. Nothing should be uncommitted. Otherwise stop and tell me.
- **Read first:** `docs/DEVELOPMENT.md`, `docs/ASSUMPTIONS.md`, `app/domain/interfaces.py`, `app/domain/types.py`, `app/dependencies.py`, `app/stubs/` and `sample_docs/README.md`. Also assumptions A-05, A-06, A-15 and A-16, and sections 4.6 and 6.1 of the guide.
- Where this file and the code disagree about what exists, **follow the code** and mention it in the report.

## Rules

1. **Commits:** you make them, I push. Allowed: `git status`, `diff`, `log`, `show`, `add`, `commit`. Never `push`, `pull`, `merge`, `rebase`, `reset`, `stash`, `restore`, switch branches or rewrite history.
2. **Change only your module's files:** `app/repositories/vector_store.py`, `app/services/policy.py`, `app/services/retrieval.py`, `scripts/search.py`, your own `_build_...` functions in `app/dependencies.py`, your own tests, and your own section in the docs.
3. **Don't change** `domain/`, `models/`, `migrations/`, `core/config.py`, `pyproject.toml` or the requirements files. ME3 already added what you need. If something is missing, stop and tell me, so I can ask M5.
4. **Keep the stubs**, and leave every `*_IMPL` default on `stub`. M5 switches them on during integration.
5. **Never log** questions, answers, document text, file names, tokens or passwords.
6. Write tests first for the main behaviour. Unit tests must run without Docker, Ollama or P3.
7. Windows PowerShell commands. Don't delete volumes, containers or databases that you didn't create.

## Tasks

### 1. `VectorStore` with pgvector

- **`upsert`:** in one transaction, replace everything stored for each document version in the call. Write the `chunk` and `embedding` rows. The `document` row already exists; M1 creates it. Check the list lengths and vector sizes first.
- **`search`:** one SQL query that joins `document`, `chunk` and `embedding`, with the access filter in its `WHERE`:
  - only versions with `is_active`, whatever their status;
  - only vectors of the configured `EMBEDDING_MODEL` and `EMBEDDING_MODEL_VERSION`, because vectors of different models can't be compared. The stub embeddings are stored as `stub-embedding`, so search finds them only in tests that use that name;
  - sorted by cosine distance, and by chunk id when equal, so results are repeatable;
  - the score is `1 - distance`.
- An empty `AccessFilter()` returns an empty list without a query. Pass all values as SQL parameters.
- **`delete_document`:** as the interface says. Never delete `document` rows.
- No vector index. ME3 recorded why: exact search is fast enough for our size and never misses a match.

### 2. `PolicyService`

Follow the rules that `StubPolicyService` already shows:

| User | Sees |
|---|---|
| ADMIN or TRAINER | everything |
| LEARNER | general documents and those of enrolled courses |
| no known role | nothing |

- Ask `P3Client` only for learners. If P3 can't answer, let the 503 through. Never treat that as "no courses" or "all courses".
- A learner who names a course they aren't enrolled in gets `ForbiddenError`, with the same message when the course doesn't exist.
- Someone with several roles gets the widest one.

### 3. `Retriever`

- In this order: policy, embed the question, search. A refused question must never reach the embedding model.
- With `RETRIEVAL_MIN_SCORE` above 0, leave out weaker chunks. Keep the default at 0 for now.
- **Measure it:** list the best score for the questions in `evaluation/questions.json`, those with an answer and those without, and put the table in the report. M4 and M6 use it to choose a value.

### 4. `scripts/search.py`

`python -m scripts.search "question" --role LEARNER --courses 1,2,3` prints rank, score, document, page, section and the first words. It uses a fixed list of courses in place of P3, so it works without P3. Give your own `P3Client` with `build_components(settings, database, p3=...)`. The course numbers stand for the sample course ids.

## Security tests (the most important part)

Insert your own `document` rows, so you don't depend on M1.

- **The SQL and `AccessFilter.allows` must agree.** Go through every combination of visibility, course, role, enrolment and `only_course_id`, and compare both.
- A learner never gets a trainer document or another course's document, even when it is the closest match by far.
- Forbidden chunks don't use up places: with `top_k=5` and ten closer forbidden chunks, the learner still gets five allowed ones.
- Text such as `' OR 1=1 --` as a course id finds nothing and breaks nothing.
- An inactive version is never found. Switching versions shows the old or the new one, never both.

## Done when

- With M3's three settings on `real`, all the tests above pass against real Postgres.
- `search.py` gives sensible results for the sample documents. If M1 and M2 aren't merged yet, load a few chunks with a small test helper, and say so.

## Finish

Run `ruff check .`, `ruff format --check .`, `mypy app` and `pytest --cov`. Then make **one commit**: `feat(retrieval): pgvector search with access filters inside the query`.

**Final report** (short):
1. Result of every check above and in "Done when". If you didn't run one, say "not run" and why.
2. Decisions this file didn't cover, and anything another module must know.
3. PR title, description and merge message for a PR into `dev`.
4. **Demo:** run the same question as learner1 and learner2 with `search.py`, and show that only learner2 gets the Python course.
5. **Explain it simply:** what my module does, how it works, and three questions the instructor may ask, with short answers.
