# The dev environment. NOT DEPLOYED. Read ../../README.md first: a real deployment costs money.

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "p4-rag-assistant"
      Environment = "dev"
      ManagedBy   = "terraform"
    }
  }
}

# One key encrypts the database, the documents, the images and the secrets.
resource "aws_kms_key" "this" {
  description             = var.name
  enable_key_rotation     = true
  deletion_window_in_days = 7
}

module "budget" {
  source = "../../modules/budget"

  name              = var.name
  monthly_limit_usd = var.monthly_limit_usd
  alert_email       = var.alert_email
}

module "network" {
  source = "../../modules/network"

  name  = var.name
  cidr  = var.network_cidr
  zones = [for letter in ["a", "b"] : "${var.region}${letter}"]
}

module "eks" {
  source = "../../modules/eks"

  name               = var.name
  kubernetes_version = var.kubernetes_version
  subnet_ids         = module.network.private_subnet_ids
  kms_key_arn        = aws_kms_key.this.arn
  instance_types     = var.node_instance_types
  node_count         = var.node_count
  api_access_cidrs   = var.api_access_cidrs
}

module "data" {
  source = "../../modules/data"

  name                     = var.name
  vpc_id                   = module.network.vpc_id
  subnet_ids               = module.network.private_subnet_ids
  client_security_group_id = module.eks.security_group_id
  kms_key_arn              = aws_kms_key.this.arn
  instance_class           = var.database_instance_class
  allow_data_deletion      = var.allow_data_deletion
}

module "storage" {
  source = "../../modules/storage"

  name                = var.name
  kms_key_arn         = aws_kms_key.this.arn
  allow_data_deletion = var.allow_data_deletion
}

module "registry" {
  source = "../../modules/registry"

  name                = var.name
  kms_key_arn         = aws_kms_key.this.arn
  allow_data_deletion = var.allow_data_deletion
}

module "secrets" {
  source = "../../modules/secrets"

  name                = var.name
  kms_key_arn         = aws_kms_key.this.arn
  allow_data_deletion = var.allow_data_deletion
}

module "iam" {
  source = "../../modules/iam"

  name         = var.name
  cluster_name = module.eks.cluster_name
  namespace    = var.kubernetes_namespace
  bucket_arn   = module.storage.bucket_arn
  secret_arns  = module.secrets.arns
  kms_key_arn  = aws_kms_key.this.arn
}
