# Terraform for AWS

> **This has not been deployed.** No AWS account was used, and nothing here costs money until someone
> runs `terraform apply`. The files are checked and tested with a mocked provider, so a first real
> deployment may still show problems that only AWS can find.

## What it would create

```mermaid
flowchart TB
    Internet((Internet)) --- IGW[Internet gateway]
    subgraph VPC[VPC, two zones]
        subgraph Public[Public subnets]
            NAT[NAT gateway]
        end
        subgraph Private[Private subnets]
            subgraph EKS[EKS cluster, two small nodes]
                API[API pods]
                Worker[Worker pod]
            end
            RDS[(RDS PostgreSQL<br/>encrypted, 7 days of backups)]
        end
    end
    IGW --- NAT
    EKS -->|out only| NAT
    API --> RDS
    Worker --> RDS
    API -->|IAM role: store files| S3[S3 bucket<br/>private, encrypted, versioned]
    Worker -->|IAM role: read files| S3
    API --> SM[Secrets Manager]
    Worker --> SM
    EKS -->|pulls images| ECR[ECR<br/>tags never change]
    Budget[Budget] -->|email| Person((You))
```

| Module | Contains |
|---|---|
| `network` | VPC, public and private subnets in two zones, one NAT gateway, private route to S3 |
| `eks` | cluster, two small nodes, Pod Identity (gives a pod its own IAM role), enforced NetworkPolicies |
| `data` | PostgreSQL that only the cluster can reach. RDS makes the admin password itself |
| `storage` | bucket for documents. Old versions are deleted after 30 days |
| `registry` | image registry that scans every image and keeps the last 20 |
| `secrets` | an empty entry for `DATABASE_URL` |
| `iam` | one role for the API and one for the worker, and who may read the secret |
| `budget` | email at 50% spent and when 100% is expected |

## Check it (free, no account)

From the project folder, with Docker running:

```powershell
.\scripts\infra-check.ps1 -Check terraform
```

## What is missing for a real deployment

- **No stubs:** with `APP_ENV=production` the app refuses to start until all modules are real.
- **A place for the language model.** Ollama runs on our own machines now. Options: Ollama on a GPU
  node (expensive while it runs), on normal nodes (slow), or a managed service such as Amazon Bedrock
  (pay per use, but M2 and M4 need another connection, and the data goes to that service).
- **S3 storage in M1's code.** The API and the worker run on different nodes and can't share a folder.
- **DNS and TLS:** a domain, a certificate, and an ingress controller in front of P3's gateway. This
  API itself must stay private.
- **P3 in the same cluster,** or a private connection to it.
- **From Secrets Manager to Kubernetes:** something must copy the entry into the Secret
  `rag-assistant`, for example the AWS provider for the Secrets Store CSI Driver.
- The image must be copied from GitHub's registry to ECR, or `values-eks.yaml` keeps using GitHub's.

## What costs money

Everything below is billed as long as it exists, also when nobody uses it. Look up current prices for
your region before you start:

- [EKS cluster](https://aws.amazon.com/eks/pricing/) and its [nodes](https://aws.amazon.com/ec2/pricing/on-demand/)
- [NAT gateway and public IP address](https://aws.amazon.com/vpc/pricing/)
- [RDS database](https://aws.amazon.com/rds/postgresql/pricing/)
- [KMS key](https://aws.amazon.com/kms/pricing/) and [Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/)
- by use: [S3](https://aws.amazon.com/s3/pricing/), [ECR](https://aws.amazon.com/ecr/pricing/), [CloudWatch logs](https://aws.amazon.com/cloudwatch/pricing/)

Add it all up with the [AWS Pricing Calculator](https://calculator.aws/). The budget only sends an
email; it doesn't stop anything.

## Steps of a real deployment

Only after the instructor agrees, and with someone's own AWS account and budget.

1. Create the bucket for the state by hand. Copy `backend.tf.example` to `backend.tf` and
   `terraform.tfvars.example` to `terraform.tfvars` in `envs/dev`, and fill both in.
2. In `envs/dev`: `terraform init`, then `terraform plan -out dev.tfplan`. Read the plan with a second
   person, then `terraform apply dev.tfplan`.
3. Create a database user for the app. Turning on pgvector (`CREATE EXTENSION vector`) needs the admin
   user, so do that once by hand.
4. Put the connection string in the entry `p4-rag-dev/database-url` in Secrets Manager.
5. Solve the points under "What is missing", then install the chart with `values-eks.yaml`, the image
   digest and the release name `rag-assistant`, which the IAM roles expect.
6. Check `/health/ready`, ask a question through P3 and look at the audit log.

## Delete everything

The database, bucket, images and secrets are protected, so this takes two steps. **It deletes all data
for good.** In `envs/dev`:

1. Uninstall the chart and delete any Ingress or load balancer first, because Terraform doesn't know
   them and they would keep the network in use.
2. Remove the protection: `terraform apply -var allow_data_deletion=true`
3. Delete: `terraform destroy -var allow_data_deletion=true`
4. Check in the AWS console that EKS, EC2 (also volumes, load balancers and Elastic IPs), RDS (also
   snapshots) and the NAT gateway are gone. The KMS key disappears after 7 days. CloudWatch log groups
   and the bucket with the state must be deleted by hand.
5. Look at the bill again the next day.
