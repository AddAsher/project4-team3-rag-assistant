# Milestone ME2: Ollama, Audit Log, Security Scans, Helm and Terraform (P4 RAG Assistant, Team 3)

> **For Claude Code.** Read this whole file before changing anything. Also read `docs/ASSUMPTIONS.md`, `docs/DEVELOPMENT.md`, `compose.yml`, `compose.p3.yml`, `app/core/config.py`, `app/dependencies.py`, `app/domain/interfaces.py`, the existing migrations and CI workflow, and sections 6.4, 6.6, 8.1 and 9 of the design guide in `docs/`.
>
> Where this file and the code disagree about what exists, **follow the code** and mention it in the report.
>
> Naming: ME0, ME1… are Albert's milestones. M1–M6 are team modules. Albert owns M5.

## Goal

1. **Ollama is connected**, so M2 (embeddings) and M4 (LLM) can start their real modules without an API key.
2. **Audit log** for document administration.
3. **Security scans** in CI, and a published image with a recorded digest.
4. **Helm chart** running the API and worker on Docker Desktop's Kubernetes.
5. **Terraform for AWS EKS**, validated and tested with mocks, **never deployed**.

Covers PB-15, the setup part of PB-16, and the platform rows of Sprint 3 (§11.3).

**Not in this milestone:** the real modules of M1–M4 and M6, Prometheus and Grafana, a live AWS deployment, any change to the P3 repo.

## Decisions already made

| Topic | Decision |
|---|---|
| Embeddings | Ollama, `nomic-embed-text`, 768 dimensions |
| LLM | Ollama, `llama3.2:3b` |
| Where Ollama runs | Installed as a normal app on each developer's machine, not in Compose or Kubernetes |
| Kubernetes | Docker Desktop's cluster for the demo |
| AWS | Terraform files only |

## Git rules

- **You make the commits. Albert pushes.** You may run `git status`, `diff`, `log`, `show`, `branch --show-current`, `add` and `commit`.
- **Never** run `push`, `pull`, `fetch`, `merge`, `rebase`, `reset`, `checkout`/`switch`, `stash`, `restore`, `revert`, `tag`, or anything that rewrites history.
- **Before starting:** you should be on `module/m5-api` with ME0 and ME1 in its history. The only uncommitted file allowed is this milestone file. Otherwise stop and report.
- Never commit `.env`, `secrets/`, Terraform state or `.terraform/`, kubeconfig files, real secret values or `.claude/`. Do commit `.terraform.lock.hcl`.

## Hard rules

1. **Nothing may cost money or touch the cloud.** Never run `terraform apply`, `destroy` or a real `plan`, never use AWS credentials, and never add them to CI.
2. **Kubernetes: only the `docker-desktop` context.** Pass `--context docker-desktop` (kubectl) or `--kube-context docker-desktop` (helm) on every command, and use only the namespace `p4-rag`. If that context doesn't exist or isn't running, do every other task and all offline chart checks, then report the live part as "not run". Don't switch Docker or Kubernetes settings yourself.
3. **Don't install programs on Albert's PC.** If Terraform, gitleaks, Trivy or another tool is missing, run it from its official Docker image. If `helm` is missing, do the offline checks with its Docker image and report the live part as "not run".
4. **Don't implement other modules.** Task 1 gives M2 and M4 a tested connection to Ollama. It doesn't replace their stubs.
5. **Existing behaviour and gates stay:** stubs still refuse to start in `staging` and `production`, coverage stays at 80% or above, and the contract test stays green.
6. **CI must not need Ollama, P3, Kubernetes or any secret** other than GitHub's own token.
7. **Never log or audit** tokens, secrets, questions, answers, document text or file names.
8. **Protect local data:** don't delete volumes or models that belong to anything else.

## Tasks

### Task 1: Connect Ollama (tests first)

- **Dependency:** `langchain-ollama`, plus only what it needs. Regenerate the pinned requirements files with the documented command.
- **Settings:**

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER`, `EMBEDDING_PROVIDER` | `ollama` | the only allowed value for now |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Compose sets `http://host.docker.internal:11434` |
| `LLM_MODEL` | `llama3.2:3b` | |
| `EMBEDDING_MODEL` | `nomic-embed-text` | |
| `EMBEDDING_DIMENSION` | 768 | checked against what the model really returns |
| `LLM_TIMEOUT_SECONDS` | 50 | must stay below the gateway's 60 |
| `LLM_CONTEXT_TOKENS` | 4096 | set explicitly; Ollama silently cuts prompts that are too long |
| `LLM_MAX_OUTPUT_TOKENS` | 400 | |
| `LLM_TEMPERATURE` | 0 | |
| `OLLAMA_KEEP_ALIVE` | `30m` | keeps the model loaded between questions |

- **`app/integrations/ollama.py`:** two small factories, one returning a LangChain chat model for M4 and one returning a LangChain embeddings object for M2, both built from settings.
  - `nomic-embed-text` expects the prefix `search_document: ` on stored text and `search_query: ` on questions. Check whether the current LangChain package or Ollama adds them. If not, add them here so nobody forgets, and make sure they are never added twice.
  - Ollama unreachable, model not pulled, or timeout → the existing `SERVICE_UNAVAILABLE` error (503), with a log line that says which and what to do. The response must not contain the internal URL.
- **Compose:** set the container URL for `api` and `worker`, and add `extra_hosts: host.docker.internal:host-gateway` so it also works on Linux.
  - If a container can't reach Ollama on Albert's PC, find the cause and report it. Don't change Ollama to listen on all network interfaces, because it has no login.
- **`scripts/ollama_check.py`**, for every teammate:
  1. Ollama is running, and both models are present (if not, print the `ollama pull` command);
  2. an embedding has 768 numbers;
  3. a **speed test**: about 5 chunks of 900 characters from `sample_docs/` plus a question, using the guide's evidence-only prompt from §4.7. Run it once cold and 5 times warm, and print the median and slowest time, tokens per second, and whether the model ran on GPU or CPU (`ollama ps`).
- **Run the speed test** on this machine and report the numbers:
  - warm median **under 20 s**: fine;
  - **20–40 s**: usable; suggest settings that would help, such as fewer chunks or shorter answers;
  - **over 40 s**: also test `llama3.2:1b` and report both. Pull it only for this test, and don't change the default yourself.
- **Tests** use a fake HTTP server, not Ollama: success, unreachable, missing model, timeout, wrong dimension, prefixes. One optional live test is skipped when Ollama isn't running.
- **`docs/DEVELOPMENT.md`:** install Ollama, pull the two models, run the check, and two short examples showing M2 and M4 how to use the factories. Include that changing the embedding model means re-indexing every document.

### Task 2: Audit log (tests first)

- **Migration** adding `audit_event`: `id`, `occurred_at`, `actor_id`, `actor_roles`, `action`, `resource_type`, `resource_id`, `outcome`, `error_code`, `correlation_id`, with an index on time and on actor. Build it on the current migration head; there must be exactly one head afterwards.
- **Events** (guide §4.2):

| Action | When |
|---|---|
| `document.upload` | accepted, refused or failed |
| `document.reindex` | one event per document |
| `document.status` | only when refused |
| `ask` | only when refused (403). Never store the question |

- `outcome` is `SUCCESS`, `DENIED` or `FAILED`. The actor comes only from the verified token. Requests with an invalid token have no trusted actor, so they aren't audited; the normal logs cover them.
- Write events through a small `AuditLog` interface owned by M5, in their own transaction, so an event survives when the request fails. The code only ever inserts; it has no update or delete.
- If the event can't be written, log an error with the correlation id and let the request continue. Record this choice in the assumptions.
- Requests that the P3 gateway refuses never reach P4, so they appear in the gateway's logs, not here. Say so in the docs.
- **Docs:** a PowerShell command that shows the last 20 events, for the demo.

### Task 3: Security scans and published image

- **`.github/workflows/security.yml`** on pull requests to `dev` and `main`, pushes to `dev`, and weekly:

| Scan | Tool |
|---|---|
| Vulnerable Python packages | `pip-audit` on the pinned requirements |
| Secrets in the repo and its history | gitleaks |
| Risky code (SAST) | ruff's security rules or bandit; pick one |
| Docker image | Trivy |
| Dockerfile, Helm, Terraform | Trivy config scan |

  - Fail on HIGH and CRITICAL findings that have a fix. Report the rest without failing.
  - **Fix findings properly:** update the package or base image. Add an ignore only for a proven false positive, with a comment and an expiry date, and list each one in the report.
- **`scripts/security-scan.ps1`:** runs the same scans locally through Docker. Works in PowerShell 5.1.
- **`.github/workflows/image.yml`** on push to `dev`: build once, scan it, push to `ghcr.io/addasher/p4-rag-assistant` with the full commit SHA as the tag, attach an SBOM, and write the image digest to the job summary. The `packages: write` permission belongs to this job only.
- Pin third-party actions to a commit SHA. Keep default permissions at `contents: read`.
- **Dockerfile:** pin the base image by digest, stay non-root, and work with a read-only root filesystem (a writable `/tmp` is allowed).

### Task 4: Helm chart

`deploy/helm/rag-assistant/`:

- **API Deployment** (2 replicas) and **worker Deployment** (1 replica), scaled separately, using the same image.
- **Migrations:** a Job that runs `alembic upgrade head`. The API and worker wait for the database to be at the latest migration before they start. Don't use a `pre-install` hook together with the bundled database: the hook would run before the database exists, and the install would hang.
- **Probes:** startup and liveness on `/health`, readiness on `/health/ready`. Give the worker a suitable check that isn't HTTP.
- **Security:** non-root, read-only root filesystem, no privilege escalation, all capabilities dropped, `RuntimeDefault` seccomp, its own ServiceAccount without an API token mounted.
- **Resources:** requests and limits on every container.
- **Config** in a ConfigMap. **Secrets** only by reference to an existing Kubernetes Secret; the chart never contains values. For local use, a script creates that Secret with a random password if it doesn't exist.
- **ClusterIP Service**, and an optional Ingress that is off by default.
- **HPA**, off by default, because it needs load numbers and a metrics server.
- **NetworkPolicies:** only the API and worker reach the database, and the API accepts traffic only on its port. Docker Desktop may not enforce these; check and report it honestly.
- **Shared storage volume** for uploaded files, mounted in the API and worker. Follow the storage location the code uses, if M1 has added one.
- **Values files:**
  - `values-local.yaml`: bundled single Postgres with pgvector and a persistent volume, locally built image, `APP_ENV=dev`, and Ollama and P3's identity service through `host.docker.internal`;
  - `values-eks.yaml`: image by digest, managed database, no bundled Postgres, `APP_ENV=production`. It's documented as not runnable while stubs are active, and as needing S3 storage from M1 and an LLM endpoint.
- **`scripts/k8s.ps1`** with `up`, `status`, `forward`, `down`. `up` builds the image, creates the namespace and Secret, installs the chart and waits. `down` uninstalls but keeps the data volume, unless `-DeleteData` is given.
- **Local image:** depending on its mode, Docker Desktop's cluster may not see locally built images. Check, and handle it in the script or explain what's needed.
- **CI:** `helm lint`, render both values files, and validate the output with kubeconform.

**Live check** on `docker-desktop`:
1. `k8s.ps1 up` from nothing; everything becomes ready.
2. Through `kubectl port-forward`: health works, no token gives 401, and a real P3 token (P3 running in Compose) gets a stub answer. If P3 isn't running, start it with its own script and stop it afterwards.
3. **Self-healing:** send steady requests to the Service from inside the cluster, delete one API pod, and report how many requests failed and how long the replacement took.
4. **Scaling:** go to 3 replicas and back.
5. **Upgrade and rollback:** change a harmless setting, `helm upgrade`, then `helm rollback`.
6. Check that Ollama is reachable from a pod.
7. `k8s.ps1 down`.

Save the output of steps 1, 3 and 5 for the presentation, outside the repo, and tell Albert where.

### Task 5: Terraform for AWS

`infra/terraform/`, with `modules/` and one environment in `envs/dev/`. Cover the guide's §9.6 list, and keep it small and readable:

| Module | Contains |
|---|---|
| `network` | VPC, public and private subnets in 2 zones, one NAT gateway |
| `eks` | cluster, one small managed node group, workload identity |
| `data` | private, encrypted RDS PostgreSQL with backups (pgvector is enabled by our migration) |
| `storage` | private, encrypted, versioned S3 bucket for documents, with a lifecycle rule |
| `registry` | ECR with immutable tags, scan on push and a retention rule |
| `secrets` | Secrets Manager entries **without values**, readable only by the app's role |
| `iam` | separate least-privilege roles for the API and the worker |
| `budget` | a monthly AWS budget with an email alert; the address is a variable |

- Well-known community modules are fine if their versions are pinned.
- Region, sizes and names are variables with cheap defaults. Never output secret values; mark sensitive variables.
- Remote state in encrypted S3 with locking, as an example file only (`backend.tf.example`).
- **Checks, locally and in CI:** `fmt -check`, `init -backend=false`, `validate`, and `terraform test` with **mocked providers**, so no AWS account is needed. Test at least: the database isn't public, the bucket blocks public access and is encrypted, and ECR tags are immutable.
- **`infra/terraform/README.md`:** a diagram, what would happen on a real deployment, the steps in order, what costs money (link to AWS pricing rather than quoting totals), **how to delete everything**, and a clear statement at the top that **this has not been deployed**. Explain what's missing for a real deployment: where the LLM would run, M1's S3 storage, and DNS with TLS.

### Task 6: Docs

- **`README.md`:** Ollama in the quick start, a "Run on Kubernetes" section, and the updated diagram.
- **`docs/DEPLOYMENT.md`:** Compose, local Kubernetes and AWS compared; the scripts; rollback; where secrets live in each.
- **`docs/ASSUMPTIONS.md`:** close A-13 (provider) and update A-14 (EKS) using the decisions at the top of this file. For A-14, write "Terraform prepared, not deployed; instructor's confirmation pending". Add entries, with the next free numbers, for: Ollama as a local app; context and timeout settings; audit behaviour when a write fails; scan rules; bundled Postgres for local use only; Terraform tested with mocks.
- **`CONTRIBUTING` or `docs/DEVELOPMENT.md`:** what to do when a security scan fails.

## Commits

1. `feat: connect Ollama for embeddings and chat, and add the audit log` — after Task 2; includes this milestone file
2. `ci: security scans and published image with SBOM and digest` — after Task 3
3. `feat(deploy): Helm chart for Kubernetes and Terraform for AWS EKS, with docs` — after Task 6

If a fix is needed afterwards, make one `fix: …` commit and say so.

## Acceptance checks

| Check | Expected |
|---|---|
| ruff, mypy, pytest, coverage | pass; report numbers |
| Alembic | one head; upgrade → downgrade → upgrade works |
| `ollama_check.py` on the PC, and Ollama from inside the API container | pass |
| Speed test | numbers reported, with GPU or CPU |
| Ollama stopped (test with a wrong port, don't stop Albert's app) | 503 in the normal error shape, no internal URL |
| Compose stack, with and without `compose.p3.yml` | still works |
| Audit | upload, refused upload and reindex each create the right event, with no question text or file names |
| Local security scan | no fixable HIGH or CRITICAL findings; list what was fixed |
| Workflows | `actionlint` clean |
| Helm lint, render, kubeconform for both values files | pass |
| Live Kubernetes steps 1–7 | pass (or "not run" with the reason) |
| Terraform fmt, validate, mocked tests | pass |
| No AWS call was made | confirmed |
| `git status` | clean |

Finish by stopping everything you started.

## Final report

Keep it short; Albert reads this before pushing.

1. **Check results** for every row, with real results. If you didn't run one, say "not run" and why.
2. **Speed test numbers,** and whether `llama3.2:3b` is good enough for a live demo.
3. **What you built,** decisions this file didn't cover, and anywhere the code differed from this file.
4. **Security findings** and how each was fixed; any ignores.
5. **Kubernetes results:** start time, failed requests while a pod was deleted, rollback result, whether NetworkPolicies are enforced.
6. **Commits:** `git log --oneline`.
7. **PR description and merge message** for `module/m5-api` → `dev`. Describe only ME2.
8. **After the merge:** any one-time step Albert must do on GitHub, such as making the package public.
9. **Team message** for Discord: install Ollama, pull the two models, run the check; what M2 and M4 can use now; that the embedding model is final; what to do if a scan fails.
10. **Demo steps** for this part, under one minute, and where the saved output is.
11. **Explain it simply,** for the presentation: why a self-hosted model, what Kubernetes adds over Compose, what happens when a pod dies, what Terraform would create and why it isn't deployed, and what the audit log is for.
