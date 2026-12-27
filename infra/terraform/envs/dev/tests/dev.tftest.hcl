# Runs without an AWS account: the provider is a mock that makes up values and calls nothing.
#   terraform test

mock_provider "aws" {
  # Make up the values already while planning, so that nothing has to be "created".
  override_during = plan

  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::mock-documents" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/mock" }
  }
}

variables {
  alert_email = "test@example.com"
}

run "database_is_private_and_encrypted" {
  command = plan
  module { source = "../../modules/data" }
  variables {
    name                     = "test"
    vpc_id                   = "vpc-1"
    subnet_ids               = ["subnet-1", "subnet-2"]
    client_security_group_id = "sg-cluster"
    kms_key_arn              = "arn:aws:kms:eu-west-1:123456789012:key/mock"
    instance_class           = "db.t4g.micro"
    allow_data_deletion      = false
  }

  assert {
    condition     = aws_db_instance.this.publicly_accessible == false
    error_message = "The database must not be public."
  }
  assert {
    condition     = aws_db_instance.this.storage_encrypted
    error_message = "The database must be encrypted."
  }
  assert {
    condition     = aws_db_instance.this.backup_retention_period >= 7
    error_message = "Keep backups for at least 7 days."
  }
  assert {
    condition     = aws_db_instance.this.deletion_protection && !aws_db_instance.this.skip_final_snapshot
    error_message = "The database must be protected against deletion."
  }
  assert {
    condition     = aws_db_instance.this.manage_master_user_password && aws_db_instance.this.password == null
    error_message = "RDS must manage the password, so it never gets into the state."
  }
  assert {
    condition = (
      aws_vpc_security_group_ingress_rule.cluster.referenced_security_group_id == "sg-cluster"
      && aws_vpc_security_group_ingress_rule.cluster.cidr_ipv4 == null
    )
    error_message = "Only the cluster may connect to the database."
  }
}

run "bucket_is_private_and_encrypted" {
  command = plan
  module { source = "../../modules/storage" }
  variables {
    name                = "test"
    kms_key_arn         = "arn:aws:kms:eu-west-1:123456789012:key/mock"
    allow_data_deletion = false
  }

  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.documents.block_public_acls,
      aws_s3_bucket_public_access_block.documents.block_public_policy,
      aws_s3_bucket_public_access_block.documents.ignore_public_acls,
      aws_s3_bucket_public_access_block.documents.restrict_public_buckets,
    ])
    error_message = "The bucket must block all public access."
  }
  assert {
    condition = alltrue(flatten([
      for rule in aws_s3_bucket_server_side_encryption_configuration.documents.rule : [
        for default in rule.apply_server_side_encryption_by_default : default.sse_algorithm == "aws:kms"
      ]
    ]))
    error_message = "The bucket must be encrypted."
  }
  assert {
    condition     = aws_s3_bucket_versioning.documents.versioning_configuration[0].status == "Enabled"
    error_message = "The bucket must keep old versions."
  }
}

run "image_tags_never_change" {
  command = plan
  module { source = "../../modules/registry" }
  variables {
    name                = "test"
    kms_key_arn         = "arn:aws:kms:eu-west-1:123456789012:key/mock"
    allow_data_deletion = false
  }

  assert {
    condition     = aws_ecr_repository.this.image_tag_mutability == "IMMUTABLE"
    error_message = "Image tags must be immutable."
  }
  assert {
    condition     = aws_ecr_repository.this.image_scanning_configuration[0].scan_on_push
    error_message = "Images must be scanned."
  }
}

run "each_role_can_do_only_its_own_work" {
  command = plan
  module { source = "../../modules/iam" }
  variables {
    name         = "test"
    cluster_name = "test"
    namespace    = "p4-rag"
    bucket_arn   = "arn:aws:s3:::mock-documents"
    secret_arns  = { database-url = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:mock" }
    kms_key_arn  = "arn:aws:kms:eu-west-1:123456789012:key/mock"
  }

  assert {
    condition     = jsondecode(aws_iam_role_policy.this["api"].policy).Statement[0].Action == ["s3:PutObject"]
    error_message = "The API only stores files."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.this["worker"].policy).Statement[0].Action == ["s3:GetObject"]
    error_message = "The worker only reads files."
  }
  assert {
    condition = alltrue([
      for policy in aws_iam_role_policy.this : !strcontains(policy.policy, "\"*\"")
    ])
    error_message = "No role may have access to everything."
  }
  assert {
    condition     = jsondecode(aws_secretsmanager_secret_policy.this["database-url"].policy).Statement[0].Effect == "Deny"
    error_message = "Only the app may read the secrets."
  }
}

run "whole_environment_fits_together" {
  command = plan

  assert {
    condition     = length(module.network.private_subnet_ids) == 2
    error_message = "The cluster and the database need two zones."
  }
}

run "kubernetes_api_is_not_public" {
  command = plan
  module { source = "../../modules/eks" }
  variables {
    name               = "test"
    kubernetes_version = "1.35"
    subnet_ids         = ["subnet-1", "subnet-2"]
    kms_key_arn        = "arn:aws:kms:eu-west-1:123456789012:key/mock"
    instance_types     = ["t3.medium"]
    node_count         = 2
    api_access_cidrs   = []
  }

  assert {
    condition     = aws_eks_cluster.this.vpc_config[0].endpoint_public_access == false
    error_message = "The Kubernetes API must be private unless you list addresses."
  }
}

run "kubernetes_api_cannot_be_opened_to_everyone" {
  command = plan
  variables {
    api_access_cidrs = ["0.0.0.0/0"]
  }
  expect_failures = [var.api_access_cidrs]
}
