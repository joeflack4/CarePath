# Reads the database's password from Parameter Store while Terraform runs. It is ephemeral: with password_wo, it is in no
# plan and no state. "make aws-up" puts it there first (scripts/aws_secrets.py).
# A module of its own, because "terraform test" mocks can't stand in for an ephemeral resource, only for a module.

variable "arn" {
  description = "The parameter's"
  type        = string
}

ephemeral "aws_ssm_parameter" "password" {
  arn = var.arn
}

output "value" {
  value     = ephemeral.aws_ssm_parameter.password.value
  ephemeral = true
}

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}
