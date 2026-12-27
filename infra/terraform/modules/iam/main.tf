# One role for the API and one for the worker, each with only what it needs. A pod gets its role
# through its ServiceAccount (EKS Pod Identity), so there are no access keys.

variable "name" { type = string }
variable "cluster_name" { type = string }
variable "namespace" { type = string }
variable "bucket_arn" { type = string }
variable "secret_arns" { type = map(string) }
variable "kms_key_arn" { type = string }

locals {
  roles = {
    # Stores an uploaded file.
    api = { s3 = ["s3:PutObject"], kms = ["kms:Decrypt", "kms:GenerateDataKey"] }
    # Reads it to make the chunks.
    worker = { s3 = ["s3:GetObject"], kms = ["kms:Decrypt"] }
  }
}

resource "aws_iam_role" "this" {
  for_each = local.roles

  name = "${var.name}-${each.key}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
    }]
  })
}

resource "aws_iam_role_policy" "this" {
  for_each = local.roles

  name = "app"
  role = aws_iam_role.this[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "Documents"
        Effect   = "Allow"
        Action   = each.value.s3
        Resource = "${var.bucket_arn}/documents/*"
      },
      {
        Sid      = "Secrets"
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = values(var.secret_arns)
      },
      {
        Sid      = "Encryption"
        Effect   = "Allow"
        Action   = each.value.kms
        Resource = var.kms_key_arn
      },
    ]
  })
}

# The names of the ServiceAccounts in the Helm chart, for a release called rag-assistant.
resource "aws_eks_pod_identity_association" "this" {
  for_each = local.roles

  cluster_name    = var.cluster_name
  namespace       = var.namespace
  service_account = "rag-assistant-${each.key}"
  role_arn        = aws_iam_role.this[each.key].arn
}

# Nobody else can read the values. An administrator would first have to change this policy, which
# leaves a trace in CloudTrail.
resource "aws_secretsmanager_secret_policy" "this" {
  for_each = var.secret_arns

  secret_arn = each.value
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "OnlyTheApp"
      Effect    = "Deny"
      Principal = "*"
      Action    = "secretsmanager:GetSecretValue"
      Resource  = "*"
      Condition = {
        ArnNotEquals = { "aws:PrincipalArn" = [for role in aws_iam_role.this : role.arn] }
      }
    }]
  })
}
