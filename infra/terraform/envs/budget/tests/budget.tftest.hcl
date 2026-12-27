mock_provider "aws" {}

variables {
  aws_account_id    = "123456789012"
  monthly_limit_usd = 50
  email             = "someone@example.com"
}

run "five_alerts" {
  command = plan

  assert {
    condition = toset([for n in aws_budgets_budget.monthly.notification : "${n.threshold} ${n.notification_type}"]) == toset([
      "25 ACTUAL", "50 ACTUAL", "80 ACTUAL", "100 ACTUAL", "100 FORECASTED",
    ])
    error_message = "An alert is missing"
  }
}
