# Milestone ME1: Gateway Route and Chat Page (P4 RAG Assistant, Team 3)

> **For Claude Code.** Read this whole file before changing anything. This milestone changes **two repos** that sit next to each other:
>
> | Short name | Folder | Branch you should be on |
> |---|---|---|
> | **P3** | `project3-team3-lms-microservices` | `feature/p4-assistant` |
> | **P4** | `project4-team3-rag-assistant` | `module/m5-api` |
>
> Also read:
> - **P4:** `docs/ASSUMPTIONS.md`, `docs/DEVELOPMENT.md`, `compose.yml`, `app/schemas/`, `app/core/errors.py`, and sections 5.1, 5.4 and 5.5 of the design guide in `docs/`.
> - **P3:** `docs/FRONTEND.md`, `platform/api-gateway/README.md`, the gateway's routes and RBAC rules (in `config-repo/` and its own `application.yml`), the gateway's matrix and drift tests, `infra/edge/`, `scripts/lms.ps1`, and `docs/ASSUMPTIONS.md` entries on the gateway and frontend.
>
> Where this file and the P3 code disagree about how P3 works, **follow the code** and mention it in the report.
>
> Naming: ME0, ME1… are Albert's milestones. M1–M6 are team modules. Albert owns M5 in P4.

## Goal

A user signs in to the real LMS, opens **Knowledge Assistant**, asks a question, and gets an answer with its sources. The request goes React → P3 gateway → P4 API. The answers still come from P4's stubs, so this doesn't wait on any teammate. When teammates replace their stubs, this page shows real answers without further changes.

Covers the React and gateway parts of the guide's Sprint 2 (§11.2, §5.4) and Phase 4.

**Not in this milestone:**
- real retrieval or LLM answers;
- a course picker (P4's enrolment lookup is still a stub, so real P3 course ids would return 403; it comes after M6's P3 client);
- clickable document links (P4 has no endpoint that serves documents; show the source details instead);
- an upload page (uploads are shown in Swagger);
- stage and prod-like deployment of P4, Kubernetes, metrics.

## Git rules

- **You make the commits. Albert pushes.** In both repos you may run `git status`, `diff`, `log`, `show`, `branch --show-current`, `add` and `commit`.
- **Never** run `push`, `pull`, `fetch`, `merge`, `rebase`, `reset`, `checkout`/`switch`, `stash`, `restore`, `revert`, `tag`, or anything that rewrites history.
- **Before starting,** check the branch and status in **both** repos. The only uncommitted file allowed is this milestone file in P4's `docs/milestones/`. Otherwise stop and report.
- Never commit `.env*` (except examples), `secrets/`, `node_modules/`, `dist/`, `target/`, `.venv/`, screenshots or `.claude/`.

## Hard rules

1. **Don't change P3's business services** or other modules' pages. In P3 you may change the gateway, its config, the edge config, the frontend's new assistant feature with its menu entry and route, `contracts/openapi/` (one new file), tests and docs.
2. **P3 must work without P4 running.** The only difference is that the assistant page says the service is unavailable.
3. **Keep P3's gates:** 95% on the gateway, and the frontend's Jest thresholds.
4. **Use what P3's frontend already has:** API client, auth, error handling, components, styles. No new UI or state library.
5. **Never trust the browser for identity.** Send only `question`, `session_id` and `course_id`.
6. **Show answers as plain text.** No `dangerouslySetInnerHTML` and no Markdown or HTML rendering, because answers will later contain text from uploaded documents.
7. **Never log or store questions and answers in the browser** (no `localStorage`, `sessionStorage` or analytics). Keep the conversation in React state.
8. **Protect local data.** Don't delete volumes or run P3's `reset`. Don't change or lock seed users.
9. **Docker must be running.** If it isn't, stop and ask.

## Tasks

### Task 1: Check that P3 still works

1. Start P3 with `.\scripts\lms.ps1 up` and run its smoke test.
2. If it fails, **stop and report** the failing check and the likely cause. The last automatic deploy of P3's `dev` failed (PR #71, course module). The reason hasn't been checked, so this is where a real problem would show up.
3. Run the gateway and frontend test suites once, unchanged, and note the baseline.

### Task 2: Connect P4 to the P3 stack (P4 repo)

- Add **`compose.p3.yml`**, used on top of `compose.yml`:
  - attaches **only** the `api` container to P3's Docker network as an external network (look up its real name with `docker network ls`), with the alias **`rag-assistant`**. It also stays on P4's own network;
  - sets `JWKS_URL=http://identity-service:8081/.well-known/jwks.json` and `P3_BASE_URL=http://api-gateway:8080`;
  - clears `JWKS_FILE`, so only real P3 tokens are accepted.
- The command to document:

  ```powershell
  docker compose -f compose.yml -f compose.p3.yml up -d --build --wait
  ```

- Check: a real P3 login token works against `http://localhost:8000/api/v1/ask`, and a `dev_token.py` token gets 401 in this mode.
- **Contract file:** a small script writes the app's OpenAPI document to `docs/openapi.json`, and a test fails when that file is out of date. P3's frontend types are generated from it.

### Task 3: Gateway route (P3 repo, tests first)

- **Routes** to `${RAG_ASSISTANT_URI:http://rag-assistant:8000}`, in both places the gateway keeps its routes so the drift test passes:

| Path | Allowed roles | Response timeout | Max request size |
|---|---|---|---|
| `POST /api/v1/ask` | any signed-in user | **60 s** | 64 KB |
| `POST /api/v1/documents` | ADMIN | 60 s | 21 MB (20 MB file plus form data) |
| `GET /api/v1/documents/*` | ADMIN | default | – |
| `POST /api/v1/reindex` | ADMIN | default | 64 KB |

- **Timeout:** set it per route. Don't raise the global timeout. LLM answers can take longer than the gateway's normal limit.
- **Too large → 413** in P3's normal error body, with code `FILE_TOO_LARGE` for documents and `REQUEST_TOO_LARGE` for the others. This check uses `Content-Length`; P4's ingestion module (M1) still has to enforce the real file size.
- **Not reachable → 503** and **too slow → 504**, using the gateway's existing error handling.
- **No automatic retry of `POST /ask`**, because each call will cost tokens. Confirm the existing Retry filter only covers GET and HEAD.
- Existing behaviour must apply unchanged: token check, revocation, per-user rate limit, request id, and removal of client-sent `X-User-*` headers.
- **Edge nginx** (HA, stage and prod-like): give `/api/v1/ask` and `/api/v1/documents` a 60-second read timeout and allow a 21 MB body on documents. nginx's defaults would otherwise reject larger uploads. Validate the config with `nginx -t` in a container.
- **Tests:** new rows in the RBAC matrix; routing for each path; 413; 504 using a short test timeout; a slow `/ask` that passes the old limit but still succeeds (use small test values, don't wait real seconds); 503 when P4 is down.

**Commit 1 in P3** here.

### Task 4: Chat page (P3 repo, tests first)

- **Contract and types:** copy P4's `docs/openapi.json` into `contracts/openapi/` as the assistant contract, in the format the other contracts use, and generate the types with the existing `gen:api`.
- **API module** in the frontend's normal structure, with the same mock switch pattern as other modules: `VITE_MOCK_ASSISTANT`, default **off**, and included when "all mocks" is on. The browser timeout is 65 seconds, slightly longer than the gateway's.
- **Route `/assistant`** and a **Knowledge Assistant** menu entry, for every signed-in role.
- **Page:**
  - an empty state with a short explanation and 3 example questions that fill the input when clicked;
  - messages from the user and the assistant, oldest first, scrolling to the newest;
  - input with a Send button. Enter sends, Shift+Enter adds a line. 3–4000 characters after trimming, with a counter near the limit;
  - while waiting: input disabled and a "Searching course documents…" message;
  - **sources** under each answer: document name, plus page and section when present. Hide `chunk_id` behind a "details" toggle;
  - **no-answer state** when `grounded` is `false`: visibly different from a normal answer, with no sources list;
  - **New conversation** button that clears the messages and session id;
  - sends the returned `session_id` with the next question. If the server returns a different one, use the new one.
- **Errors,** shown next to the question that failed, keeping the user's text:

| Case | Message | Retry button |
|---|---|---|
| 400 | the field error | no, let them edit |
| 401 | existing session handling | – |
| 403 | "You don't have access to that course." | no |
| 429 | wait time from `Retry-After` | after the wait |
| 503 | "The assistant isn't available right now." | yes |
| 504 or browser timeout | "That took too long." | yes |
| Anything else, or offline | generic message with the trace id if there is one | yes |

- **Cancel** the request when the user leaves the page or starts a new conversation, so a late answer never appears in the wrong conversation. Only one question can be in progress at a time.
- **Accessibility:** labelled input and buttons, new answers announced with a polite live region, focus returns to the input after an answer, everything usable by keyboard.
- **Tests:** normal answer with sources; no-answer; every error row; retry; session id reuse and reset; double-click sends once; cancel on unmount; HTML in an answer appears as text; the menu entry shows for all three roles.
- Keep shortened **red → green** output for one of these, for the presentation.

**Commit 2 in P3** after Task 5.

### Task 5: Run the whole thing

- Rebuild and start P3's gateway and `web` container, with P4 running through `compose.p3.yml`.
- **`tests/api/assistant.ps1`** in P3, in the style of the existing scripts, running on PowerShell 5.1 and 7:
  1. no token → 401 from the gateway;
  2. learner1 asks → 200 with an answer, sources, `grounded: true` and a session id;
  3. a follow-up with the same session id keeps it;
  4. a question containing `abstain` → `grounded: false`, no sources (**stub mode only**; make it a switch, because it stops applying once M4's real code is in);
  5. learner1 uploads → 403 from the gateway;
  6. admin1 uploads a small Markdown file → 202, then the status call works;
  7. an extra `role` field → 400.

  If P4 isn't running, it exits with a clear message. Don't add it to P3's CI, which doesn't start P4.
- **In the browser** at `http://localhost:5173`: sign in as learner1, ask, follow up, ask an `abstain` question, stop P4 and see the 503 message, start P4 and press Retry. Check there are no console errors. If you have a browser, save screenshots of the answer, no-answer and unavailable states **outside both repos** and give Albert the folder; he needs them for the presentation. If you don't, say "not run".
- Run P3's existing smoke and gateway-security scripts again to show nothing broke.
- Stop both stacks: P4 first, then P3 with `lms.ps1 down`.

### Task 6: Docs

- **P4 `README.md`:** a "Run with the LMS" section: start P3, start P4 with `compose.p3.yml`, open the page, demo users, stop order. Update the diagram to show the gateway and React.
- **P4 `docs/ASSUMPTIONS.md`:** add entries, using the next free numbers, for: gateway route and roles; 60-second timeout and no automatic retry; size limits in two places; conversation kept only in memory in the browser; sources shown without links for now; course picker waiting for M6.
- **P4 `docs/DEVELOPMENT.md`:** how a teammate sees their real module in the chat page.
- **P3:** a short section in the gateway README and `docs/FRONTEND.md`, one entry in `docs/ASSUMPTIONS.md`, and `RAG_ASSISTANT_URI` and `VITE_MOCK_ASSISTANT` in the matching example files.

## Commits

**P3 (`feature/p4-assistant`):**
1. `feat(gateway): route the knowledge assistant with role rules, longer timeout and size limits` — after Task 3
2. `feat(frontend): knowledge assistant chat page with sources, no-answer and error states` — after Task 6; includes the API script and P3 docs

**P4 (`module/m5-api`):**
1. `feat: run with the P3 stack, publish the API contract, integration docs` — after Task 6; includes this milestone file

If a fix is needed afterwards, make one `fix: …` commit in that repo and say so.

## Acceptance checks

| Check | Expected |
|---|---|
| P3 smoke test before any change | passes |
| Gateway tests and coverage gate | pass; report numbers |
| Frontend lint, tests with coverage, build, stale-types check | pass; report numbers |
| P4 ruff, mypy, pytest | pass; report numbers |
| Edge nginx config | valid |
| `tests/api/assistant.ps1` | every step passes on PowerShell 5.1 and 7 |
| Browser walkthrough | works, no console errors (or "not run") |
| P4 stopped | page shows the unavailable message; the rest of the LMS works |
| P3 smoke and gateway-security scripts | still pass |
| `git status` in both repos | clean |

## Final report

Keep it short; Albert reads this before pushing.

1. **Check results** for every row above, with real results. If you didn't run one, say "not run" and why.
2. **What Task 1 showed** about P3's `dev`.
3. **What you built,** decisions this file didn't cover, and anywhere P3's code differed from this file.
4. **Red → green** excerpt.
5. **Commits** in each repo: `git log --oneline`.
6. **Two PR descriptions and merge messages:** P3 `feature/p4-assistant` → `dev`, and P4 `module/m5-api` → `dev`. Use P3's PR template for the P3 one.
7. **Team message** for Discord: the page exists, how to run it, how each person sees their own module in it.
8. **Demo steps** for this feature, under one minute, and where the screenshots are.
9. **Explain it simply,** for the presentation: the path of a question from browser to answer, why the browser never calls P4 directly, why `/ask` has a longer timeout and no automatic retry, and why answers are shown as plain text.
