# M6: P3 Client, Evaluation and Metrics (P4 RAG Assistant, Team 3)

> **For Claude Code.** Read this whole file before changing anything. I own module M6.

## Goal

1. Ask the real LMS which courses a learner is enrolled in.
2. Measure how good the answers are.
3. Show how the service performs in Grafana.

Covers P4-F10, P4-F12, P4-F13, PB-11, PB-13, PB-14 and PB-19.

## Before you start

- **Branch:** `module/m6-evaluation`, created from the newest `dev` **after ME3 is merged**. Check with `git branch --show-current` and `git status`. Nothing should be uncommitted. Otherwise stop and tell me.
- **Read first:** `docs/DEVELOPMENT.md`, `docs/ASSUMPTIONS.md`, `app/domain/interfaces.py`, `app/domain/types.py`, `app/dependencies.py`, `app/stubs/` and `sample_docs/README.md`. Also sections 7 and 8 of the guide, and `evaluation/questions.json`.
- Where this file and the code disagree about what exists, **follow the code** and mention it in the report.

## Rules

1. **Commits:** you make them, I push. Allowed: `git status`, `diff`, `log`, `show`, `add`, `commit`. Never `push`, `pull`, `merge`, `rebase`, `reset`, `stash`, `restore`, switch branches or rewrite history.
2. **Change only your module's files:** `app/integrations/p3_client.py`, `app/core/telemetry.py`, `evaluation/`, `infra/observability/`, `compose.observability.yml`, one line in `run()` of `app/workers/ingestion_worker.py` (see part 3), your own `_build_...` functions in `app/dependencies.py`, your own tests, and your own section in the docs.
3. **Don't change** `domain/`, `models/`, `migrations/`, `core/config.py`, `pyproject.toml` or the requirements files. ME3 already added what you need. If something is missing, stop and tell me, so I can ask M5.
4. **Keep the stubs**, and leave every `*_IMPL` default on `stub`. M5 switches them on during integration.
5. **Never log** questions, answers, document text, file names, tokens or passwords.
6. Write tests first for the main behaviour. Unit tests must run without Docker, Ollama or P3.
7. Windows PowerShell commands. Don't delete volumes, containers or databases that you didn't create.

**Do part 1 first and open its own PR,** because M3's access filter needs it. Parts 2 and 3 come after that.

## Part 1: `P3Client` (first PR)

- `GET {P3_BASE_URL}/api/v1/enrolments/me` with the user's own token. The answer is a JSON list with `courseId` and `status`. Only `CONFIRMED` and `COMPLETED` give access, as in P3's content-service.
- Pass the request id on in `X-Request-Id`. Use `P3_TIMEOUT_SECONDS`, one shared client, and don't follow redirects.
- Cache the result per user for `ENROLMENT_CACHE_SECONDS`, with a size limit, because P3's rate limit counts these calls too. Never cache an error. Never store the token itself as a key or in a log.

| P3 answers | Raise |
|---|---|
| 401 | `InvalidTokenError` |
| 403 | `ForbiddenError` |
| 429 | `RateLimitedError`, with P3's waiting time |
| anything else, a timeout, or a body that isn't as expected | `ServiceUnavailableError`. **Never an empty set** |

- Unit tests with a fake HTTP server. One live check against P3: learner1 has courses 1, 2 and 3; learner2 has 1 and 4.

Commit: `feat(p3): enrolment client for the access filter`

## Part 2: Evaluation

- **Questions:** `evaluation/questions.json` has 13 examples. Extend it to **40**, using only facts from `sample_docs/`: about 24 with an answer spread over all ten documents, 6 that no document answers, 5 on access, 3 follow-ups and 2 with an instruction hidden in the question. Read the document before writing the expected answer. A test checks the file.
- **`python -m evaluation.run`:**
  - uses its own database (`p4rag_eval`), created for the run, never the normal one;
  - loads the sample documents with the real ingestion service and `process_next_job`;
  - uses the enrolments from each case in place of P3, with your own `P3Client` in `build_components(settings, database, p3=...)`;
  - calls the retriever and the RAG service directly, so it can also see what was retrieved.
- **Measures** (§7.4): recall@k, MRR, answer correctness (the expected points are in the answer), citation validity (the cited source is an expected one and contains the point), correct no-answers, wrong no-answers, access leaks, and median and p95 time. A leak or a forbidden point makes the whole run fail.
- Matching text is a simple check. Add a column for a person's own judgement, and use it for the final numbers.
- **Compare settings** with `--experiment`: chunk sizes 500/75, 900/150 and 1400/200, each with `TOP_K` 3, 5 and 8. If the scores of answerable and unanswerable questions differ clearly, also test `RETRIEVAL_MIN_SCORE`. Choose the settings on about two thirds of the questions and report the result on the rest, so the number is honest.
- **Results** go to `evaluation/results/` as JSON and a short Markdown report, with the date, commit, models, settings and a checksum of the documents. Report what was measured, including the failures.

This part needs the real M1–M4. Until they are merged, build and test the runner with the stubs, and don't publish numbers from stubs.

## Part 3: Metrics and Grafana

- Fill in `instrument_app` and `instrument_components` in `core/telemetry.py`. Wrap the components from outside, so you don't change other modules' files. The components already hold references to each other, so a wrapper around `embeddings` or `vector_store` doesn't see the retriever's calls; measure those at the `retriever`. A LangChain callback can count the tokens.
- Use the metric names of §8.2. Labels may hold only fixed values such as route pattern, status and model. Never a user, session, document, question or raw URL.
- The API serves `/metrics`. It must not be reachable through the P3 gateway. The worker serves its own metrics on another port. ME3 has no hook for that, because `instrument_components` also runs in the API: add one line to the worker's `run()` that starts the metrics server, and tell M1, who owns that file.
- **`compose.observability.yml`** adds Prometheus and Grafana, reachable only on `127.0.0.1`. Data source and dashboard load by themselves. Choose ports that P3 doesn't use, and pin the image versions.
- **One dashboard:** requests and errors, p50 and p95 time, retrieval and model time, chunks found, no-answer rate, tokens, ingestion jobs and queue length.
- **Alerts** (Prometheus rules): many errors, slow answers, a growing queue, Ollama failing.
- Leave out distributed tracing. The request id already links the logs, and tracing is P1 in the backlog. Say so in the docs.

## Done when

- Part 1's live check passes.
- `evaluation.run` works from start to finish with one command, and writes a report.
- After a few questions, every panel of the dashboard shows data, and a test shows that no question text appears in `/metrics`.

## Finish

Run `ruff check .`, `ruff format --check .`, `mypy app` and `pytest --cov`. Then make **one commit** for parts 2 and 3: `feat(evaluation): evaluation runner, 40 questions, metrics and dashboard`.

**Final report** (short):
1. Result of every check above and in "Done when". If you didn't run one, say "not run" and why.
2. Decisions this file didn't cover, and anything another module must know.
   Also say what is still waiting for M1–M4.
3. PR title, description and merge message for a PR into `dev`.
4. **Demo:** show the evaluation report and the Grafana dashboard while someone asks questions.
5. **Explain it simply:** what my module does, how it works, and three questions the instructor may ask, with short answers.
