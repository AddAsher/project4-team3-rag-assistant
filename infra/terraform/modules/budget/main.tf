# An email when the costs of the whole AWS account get high. It warns; it doesn't stop anything.

variable "name" { type = string }
variable "monthly_limit_usd" { type = number }
variable "alert_email" {
  type      = string
  sensitive = true
}

resource "aws_budgets_budget" "this" {
  name         = var.name
  budget_type  = "COST"
  time_unit    = "MONTHLY"
  limit_amount = tostring(var.monthly_limit_usd)
  limit_unit   = "USD"

  dynamic "notification" {
    # Already spent, and expected by the end of the month.
    for_each = { ACTUAL = 50, FORECASTED = 100 }
    content {
      notification_type          = notification.key
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      comparison_operator        = "GREATER_THAN"
      subscriber_email_addresses = [var.alert_email]
    }
  }
}
