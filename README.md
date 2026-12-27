# P4 RAG Assistant (Team 3)

A Python API that answers questions about approved LMS documents and shows its sources. It works
with our P3 learning platform: users sign in there, and this API accepts the same tokens.

**Status:** the API, sign-in checks, database, audit log and the connection to Ollama are real. Ingestion, search and answers are still
**stubs** that return sample data marked `[STUB]`. Each module replaces its own.

## How it fits together

```mermaid
flowchart LR
    React[Knowledge Assistant page<br/>React, P3 repo] -->|question + token| Gateway[P3 gateway<br/>token, roles, limits]
    Gateway -->|/api/v1/ask, documents, reindex| API[FastAPI<br/>M5]
    API -->|question| RAG[RAG service<br/>M4]
    RAG --> Retriever[Retrieval and<br/>access filter<br/>M3]
    Retriever --> DB[(PostgreSQL<br/>+ pgvector)]
    API -->|upload| Ingestion[Ingestion<br/>M1]
    Ingestion --> DB
    Worker[Worker<br/>M1, M2] --> DB
    Retriever -->|enrolled courses| P3[P3 client<br/>M6]
    P3 --> Gateway
    RAG -->|prompt| Ollama[Ollama on your machine<br/>llama3.2:3b, nomic-embed-text]
    Worker -->|chunks| Ollama
    Retriever -->|question| Ollama
    API -->|audit events| DB
```

The browser only talks to the P3 gateway, never to this API directly. The arrows to Ollama are ready
to use, but the stubs don't call it yet. The API and the worker run in Docker Compose or Kubernetes.

## Quick start (Windows PowerShell)

You need Docker Desktop (running) and Python 3.12 or newer.

1. Create your settings and start everything:

   ```powershell
   Copy-Item .env.example .env
   docker compose up -d --build --wait api worker
   ```

2. Get a token. The first two lines are needed only once:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
   .\.venv\Scripts\python.exe scripts\dev_token.py --role LEARNER
   ```

3. Open <http://localhost:8000/docs>, click **Authorize**, paste the token (without `Bearer`), and
   try `POST /api/v1/ask`. A question with the word `abstain` shows the "no answer" response.

Stop with `docker compose down`. Your database stays in a Docker volume.

### Ollama

The language model and the embedding model run on your machine, without an API key. You need them as
soon as you work on M2 or M4. Install [Ollama](https://ollama.com/download), then:

```powershell
ollama pull llama3.2:3b
```

```powershell
ollama pull nomic-embed-text
```

```powershell
.\.venv\Scripts\python.exe -m scripts.ollama_check
```

The last command checks everything and measures how fast your machine answers.

## Run with the LMS

This shows the assistant inside the real LMS, with real P3 sign-in. You need both repos and Docker
Compose 2.24 or newer.

1. Start P3, in the P3 repo:

   ```powershell
   .\scripts\lms.ps1 up
   ```

2. Start P4, in this repo (it needs the `.env` from the quick start):

   ```powershell
   docker compose -f compose.yml -f compose.p3.yml up -d --build --wait api worker
   ```

3. Open <http://localhost:5173>, sign in as `learner1@lms.test` and choose **Knowledge Assistant**.
   The demo users and their password are in P3's `docs/SEED_USERS.md`. Asking works for every role;
   uploading is for `admin1@lms.test` only and has no page yet.

Stop P4 first, because it uses P3's network:

```powershell
docker compose -f compose.yml -f compose.p3.yml down
```

Then run `.\scripts\lms.ps1 down` in the P3 repo. While P4 is stopped, the LMS keeps working and the
page says that the assistant isn't available.

In this mode only real P3 tokens work; tokens from `dev_token.py` get 401.

## Run on Kubernetes

This runs two copies of the API, a worker and a database on Docker Desktop's Kubernetes. You need
[Helm](https://helm.sh/docs/intro/install/), and Kubernetes turned on in Docker Desktop's settings.

```powershell
.\scripts\k8s.ps1 up
```

```powershell
.\scripts\k8s.ps1 forward
```

The API is then at <http://localhost:8000/docs>. It accepts only real P3 tokens, so start P3 first.
Stop with `.\scripts\k8s.ps1 down`; your data stays. More in [Deployment](docs/DEPLOYMENT.md).

## Endpoints

| Endpoint | Who |
|---|---|
| `GET /health`, `GET /health/ready` | public |
| `POST /api/v1/ask` | any signed-in role |
| `POST /api/v1/documents` | ADMIN |
| `GET /api/v1/documents/{id}` | ADMIN |
| `POST /api/v1/reindex` | ADMIN |

## More

- [Development guide](docs/DEVELOPMENT.md): setup, replacing your stub, tests, common errors
- [Deployment](docs/DEPLOYMENT.md): Compose, Kubernetes and AWS, rollback, secrets
- [Terraform for AWS](infra/terraform/README.md) (not deployed)
- [Assumptions and open questions](docs/ASSUMPTIONS.md)
- [Which module owns which file](app/services/README.md)
- [Design guide](docs/P4_Enterprise_RAG_Design_HLD_LLD_Backlogs_Implementation_Guide.docx) and
  [milestones](docs/milestones/)
