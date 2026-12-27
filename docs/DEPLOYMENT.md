# Deployment

The same Docker image runs everywhere. Only the settings around it differ.

| | Docker Compose | Kubernetes on Docker Desktop | AWS EKS |
|---|---|---|---|
| For | daily work, and the LMS demo | showing scaling and self-healing | a real environment |
| Status | works | works | **files only, never deployed** |
| Start | `docker compose up` ([README](../README.md)) | `.\scripts\k8s.ps1 up` | [Terraform README](../infra/terraform/README.md) |
| API | 1 container | 2 pods, replaced when one fails | 2 pods on 2 nodes |
| Image | built on your machine | built on your machine | from the registry, by digest |
| Database | container with a volume | one pod with a volume | RDS, with backups |
| Uploaded files | a volume shared by API and worker | a volume shared by API and worker | S3 (needs M1) |
| Ollama | your machine | your machine | not decided |
| `APP_ENV` | `local` | `dev` | `production`, refuses to start with stubs |
| Works in the LMS page | yes, with `compose.p3.yml` | no, call it through `forward` | no |

## Kubernetes on Docker Desktop

Turn on Kubernetes in Docker Desktop's settings and install
[Helm](https://helm.sh/docs/intro/install/). Start P3 first, because this mode accepts only real P3
tokens. The script only touches the `docker-desktop` cluster and the namespace `p4-rag`.

| Command | What it does |
|---|---|
| `.\scripts\k8s.ps1 up` | builds the image, creates the password, installs and waits. Run it again after a change. |
| `.\scripts\k8s.ps1 status` | shows what runs |
| `.\scripts\k8s.ps1 forward` | opens the API on <http://localhost:8000>. While Compose uses that port: `-Port 8001` |
| `.\scripts\k8s.ps1 down` | stops everything and keeps the data |
| `.\scripts\k8s.ps1 down -DeleteData` | also **deletes the database, the uploaded files and the password** |

What the chart in `deploy/helm/rag-assistant` does:

- A Job updates the database first. The API and the worker wait until it is done.
- Kubernetes sends requests only to API pods that can reach the database, and restarts a pod that
  hangs. The worker has no HTTP, so it touches a file every second, which Kubernetes checks.
- Containers run without root, without extra rights and with a read-only file system.
- NetworkPolicies let only the API, the worker and the migration reach the database. Docker Desktop's
  `kind` cluster enforces them (tested). Its older `kubeadm` type may ignore them.
- Autoscaling and Ingress exist, but are off.

If pods show `ErrImagePull`, the cluster can't see your local images. Turn on "Use containerd for
pulling and storing images" in Docker Desktop's general settings.

To see the audit log:

```powershell
kubectl --context docker-desktop --namespace p4-rag exec rag-assistant-db-0 -- psql -U p4app -d p4rag -c "SELECT occurred_at::timestamp(0), action, resource_id, outcome, error_code, actor_roles FROM audit_event ORDER BY occurred_at DESC LIMIT 20"
```

## Upgrade and rollback

`up` replaces the pods one by one, so the API keeps answering. To go back, find the revision and
choose it:

```powershell
helm --kube-context docker-desktop --namespace p4-rag history rag-assistant
```

```powershell
helm --kube-context docker-desktop --namespace p4-rag rollback rag-assistant 1 --wait
```

**A rollback doesn't undo a migration.** The older image doesn't know the newer migration, so its Job
fails and the old pods keep running. If the newer version added one, first go back in the database
while the new version still runs. This can delete data, so look at the migration's `downgrade` first:

```powershell
kubectl --context docker-desktop --namespace p4-rag exec deploy/rag-assistant-api -- alembic downgrade -1
```

In Compose, go back to an older commit and run `docker compose up -d --build` again. The same rule for
migrations applies.

## Secrets

| Where | How |
|---|---|
| Compose | `.env` on your machine, ignored by Git. Only the local database password. |
| Kubernetes, local | A Kubernetes Secret with a random password, made by `k8s.ps1`. The chart only knows its name. |
| AWS | AWS Secrets Manager. Terraform creates an empty entry; a person fills it in. Pods get access through their IAM role, without keys. |
| GitHub Actions | Only GitHub's own token, and only the job that publishes the image may write packages. |

P3's public key isn't a secret, and Ollama needs no key.

## The published image

Every push to `dev` builds one image, scans it and publishes exactly that build as
`ghcr.io/addasher/p4-rag-assistant:<commit>`. The run's summary shows the digest. Use the digest to
deploy: unlike a tag, it can never point to another image. The list of everything inside (SBOM) is
attached.
