# Assumptions and decisions

Entries marked **Open** still need an answer from the team or the instructor.

| ID | Decision | Why |
|---|---|---|
| A-01 | When sources disagree, the order is: the instructor's statements, the milestone file, then the P4 design guide. | The guide calls itself a proposal, based on a 4-page brief we haven't seen. |
| A-02 | Branches: `main`, `dev`, and one module branch per member. | Same as in P2 and P3. The guide says to integrate to `main`. |
| A-03 | The Python app has its own repo. The React chat page and the gateway route go in the P3 repo. | Different language, build and release; the page and the route extend code that lives in P3. |
| A-04 | P3 tokens are used as they are: issuer `lms-identity`, audience `lms-api`. This API must not be publicly reachable without the P3 gateway. | No change needed in P3 (the guide's example audience is `p4-rag-api`). Only the gateway checks whether a token was revoked; this API would accept it until it expires. |
| A-05 | There is no `tenant_id`. | P3 has no tenants. Isolation is by role, visibility and course enrolment. |
| A-06 | Visibility is `general` (any signed-in user), `course` (enrolled learners, plus trainers and admins) or `trainer` (trainers and admins). `learner-private` is rejected. **Open:** should trainers see only their own courses? | The guide excludes private learner data without approval. |
| A-07 | PostgreSQL with pgvector holds both metadata and vectors. | One database to run, and access filters can be part of the search query. |
| A-08 | The job queue is a Postgres table, not a message broker. | Our volume is small, and it's one less service to run. |
| A-09 | Upload, status and reindex are for ADMIN only. | Only approved documents may be added, so few people should be able to add them. |
| A-10 | Invalid input returns 400, and all errors use P3's response body. | The guide asks for 400 (FastAPI's default is 422), and React can handle both APIs the same way. |
| A-11 | The Python code is synchronous. | Easier for the team, and psycopg's async mode doesn't work with Windows' default event loop. FastAPI runs these routes in a thread pool. |
| A-12 | Test coverage must be at least 80%. | The guide sets no number. |
| A-13 | Both models run in Ollama: `llama3.2:3b` answers and `nomic-embed-text` makes the embeddings (768 numbers). No key is needed. | Free, and questions and documents don't leave our machines. The column `embedding.vector` has this size (A-35). |
| A-14 | AWS EKS: Terraform prepared, not deployed; instructor's confirmation pending. The demo runs on Docker Desktop's Kubernetes. | The guide's header says EKS, but its section 2.2 leaves the cloud undecided, and a cluster costs money every hour. |

## Smaller choices made while building the skeleton

| ID | Decision | Why |
|---|---|---|
| A-15 | A learner who names a course they aren't enrolled in gets 403, and the same for a course that doesn't exist. | It doesn't reveal which courses exist. |
| A-16 | With a `course_id`, the search covers that course and documents that belong to no course. | General policies can still answer a course question. |
| A-17 | A `session_id` that is unknown, expired or someone else's starts a new conversation. | It doesn't reveal which sessions exist, and the chat keeps working after a session expires. |
| A-18 | `source_type` is one of `training_programme`, `course_material`, `learning_policy`, `technical_documentation`, `learner_guidance`. | These are the kinds of content in section 1.1 of the guide, which gives only `course_material` as an example value. |
| A-19 | Reindex answers `{"documents": [{document_id, status, status_url}]}`. One unknown id gives 404 and nothing is queued. | The guide doesn't define this response. |

## Integration with the P3 LMS

| ID | Decision | Why |
|---|---|---|
| A-20 | The P3 gateway forwards exactly four endpoints: `/ask` for any signed-in role; upload, status and reindex for ADMIN. This API checks the roles again. | The browser needs no second address, and the gateway already checks tokens, roles and rate limits. |
| A-21 | `/ask` may take 60 seconds, and nothing repeats a question automatically. The user presses Retry. | A language model can be slow. A repeated question costs a second model call and could appear twice in the conversation. |
| A-22 | Upload size is limited in two places: 21 MB per request at the gateway, `MAX_UPLOAD_MB` (20) per file here. **M1 must enforce the second one.** | The gateway stops large uploads early, but it can't check a request that doesn't state its size. The extra 1 MB is for the rest of the form. |
| A-23 | The browser keeps the conversation only in memory. A reload starts a new one. | Questions can be personal, so nothing stays behind on a shared computer. |
| A-24 | Sources are shown as text (document, page, section) without a link. | There is no endpoint yet that serves a document with an access check. |
| A-25 | The page has no course picker and sends no `course_id`. | It waits for M6's enrolment check. |
| A-26 | `docs/openapi.json` is the published contract, and P3 has a generated copy. A test fails when it is out of date. | The frontend's types come from it, so a change here can't break the page unnoticed. |

## Models, audit and platform

| ID | Decision | Why |
|---|---|---|
| A-27 | Ollama is a normal app on each developer's machine, not a container. Containers reach it through `host.docker.internal`. | It can use the graphics card, and the models are downloaded once. Ollama has no login, so it must not listen on the network. |
| A-28 | An answer may take 50 seconds (`LLM_TIMEOUT_SECONDS`), prompt and answer together 4096 tokens, the answer 400. | The gateway gives up after 60 seconds (A-21). Ollama silently cuts a longer prompt, so the size is always set. The timeout counts for the whole answer, which is why it isn't streamed. |
| A-29 | If an audit event can't be written, the request continues and an error with the request id is logged (`AUDIT_WRITE_FAILED`). | An audit problem shouldn't stop the assistant. The risk is a missing event, which the log makes visible. |
| A-30 | In the audit log, `DENIED` means refused with 403 and `FAILED` means any other error. Ids sent by the caller are stored only if they look like an id: letters, digits, `-` and `_`. **M1:** please make document ids like that. | A caller could send a question or a file name in place of an id, and those must not be stored. |
| A-31 | HIGH and CRITICAL findings that have a fix stop a pull request; the others are only shown. `pip-audit` gives no severity, so there every finding with a fix counts. An ignore needs a proof, a reason and an end date. | Without a fix there is nothing to do yet. There are no ignores now. |
| A-32 | The Helm chart's own Postgres is for local use only. On AWS the database is RDS. | It is a single copy without backups. |
| A-33 | Terraform is tested with a mocked AWS provider. That proves our settings, such as a private database, but not that AWS accepts them. | No AWS account or cost is needed. Only a real `plan` and `apply` can prove the rest. |

## Shared parts for the modules

| ID | Decision | Why |
|---|---|---|
| A-34 | There is no vector index. Search compares the question with every chunk the user may see. | With a few thousand chunks this is fast and finds every match. An approximate index picks its candidates before the access filter, so it could return too few results. Look at this again if the number of chunks grows a lot. |
| A-35 | `embedding.vector` has exactly 768 numbers. The migration stops when other sizes are stored, and deletes nothing. | A wrong vector is refused at once. A model with another size needs a new migration, `EMBEDDING_DIMENSION`, and indexing every document again. |
| A-36 | Uploaded files are in one folder that the API and the worker share: a volume in Compose and in local Kubernetes. | Simple, and enough for one machine. On AWS they run on different machines and need S3, which isn't built. |
| A-37 | Conversations, with questions and answers, are stored in the database until the session has expired and is cleaned up (`SESSION_TTL_MINUTES`). | Follow-up questions also work after a restart and with two API pods. The texts can be personal, so M4 must delete expired sessions. |
| A-38 | One `upsert` replaces all chunks of a document version. A document that is being reindexed stays searchable. | No old chunks are left when a document gets shorter, and users don't notice a reindex. |
| A-39 | The course ids in the stubs, sample documents and evaluation are those of P3's demo data. | The access rules can be tested with the real demo users. |
