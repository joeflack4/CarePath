# A monthly budget with email alerts for the whole AWS account. Apply it before anything else, and leave it.
# Its state is a local file, which git ignores. A budget with email alerts costs nothing.
#   make aws-budget limit=50 email=you@example.com

terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region              = "us-east-1" # Budgets are the account's, not a region's
  allowed_account_ids = [var.aws_account_id]

  default_tags {
    tags = {
      Project   = "CarePath"
      ManagedBy = "Terraform"
    }
  }
}

variable "aws_account_id" {
  description = "The only account that this may change. No default: the Makefile gives DEPLOY_AWS_ACCOUNT_ID"
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "An AWS account id has 12 digits."
  }
}

variable "monthly_limit_usd" {
  description = "What a month may cost before the last alert"
  type        = number
}

variable "email" {
  description = "Who the alerts go to. No default, and never committed"
  type        = string

  validation {
    condition     = can(regex("^[^@ ]+@[^@ ]+$", var.email))
    error_message = "Give an email address."
  }
}

resource "aws_budgets_budget" "monthly" {
  name         = "carepath-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_limit_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # An alert only. Nothing is stopped or deleted when the budget is passed
  dynamic "notification" {
    for_each = concat([for percent in [25, 50, 80, 100] : { percent = percent, type = "ACTUAL" }], [{ percent = 100, type = "FORECASTED" }])
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value.percent
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value.type
      subscriber_email_addresses = [var.email]
    }
  }
}
