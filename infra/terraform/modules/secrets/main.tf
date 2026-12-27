# Empty entries. A person fills them in afterwards, so no value is ever in the code or the state.
# Who may read them is decided in modules/iam.

variable "name" { type = string }
variable "kms_key_arn" { type = string }
variable "allow_data_deletion" { type = bool }

locals {
  secrets = {
    database-url = "DATABASE_URL of the app: postgresql+psycopg://...?sslmode=require"
  }
}

resource "aws_secretsmanager_secret" "this" {
  for_each = local.secrets

  name                    = "${var.name}/${each.key}"
  description             = each.value
  kms_key_id              = var.kms_key_arn
  recovery_window_in_days = var.allow_data_deletion ? 0 : 7
}

output "arns" { value = { for key, secret in aws_secretsmanager_secret.this : key => secret.arn } }
