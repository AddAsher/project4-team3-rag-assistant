# The Docker images.

variable "name" { type = string }
variable "kms_key_arn" { type = string }
variable "allow_data_deletion" { type = bool }

resource "aws_ecr_repository" "this" {
  name = var.name
  # A tag can never point to another image later.
  image_tag_mutability = "IMMUTABLE"
  force_delete         = var.allow_data_deletion

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = var.kms_key_arn
  }
}

resource "aws_ecr_lifecycle_policy" "this" {
  repository = aws_ecr_repository.this.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 20 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 20 }
      action       = { type = "expire" }
    }]
  })
}

output "url" { value = aws_ecr_repository.this.repository_url }
