# Provider configurations for CarePath demo environment

terraform {
  required_version = ">= 1.11" # Ephemeral values and write-only arguments, for the database's password

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 3.0"
    }
    time = {
      source  = "hashicorp/time"
      version = "~> 0.14"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.1"
    }
  }
}

provider "aws" {
  region              = var.aws_region
  allowed_account_ids = [var.aws_account_id] # Signed in to another account: nothing happens

  default_tags {
    tags = {
      Project     = "CarePath"
      Environment = var.environment
      Deployment  = local.deployment
      ManagedBy   = "Terraform"
    }
  }
}

# For the one ephemeral read, of the database's password (modules/db_password). The same account and region: it has a
# name of its own only so that "terraform test" can keep it apart from the mock
provider "aws" {
  alias               = "parameters"
  region              = var.aws_region
  allowed_account_ids = [var.aws_account_id]
}

# The cluster may not be there: before the first apply, or when nothing runs on AWS. Then no resource uses this provider
provider "kubernetes" {
  host                   = try(module.eks[0].cluster_endpoint, "https://cluster.invalid")
  cluster_ca_certificate = try(base64decode(module.eks[0].cluster_certificate_authority_data), null)

  exec {
    api_version = "client.authentication.k8s.io/v1beta1"
    command     = "aws"
    args        = ["eks", "get-token", "--cluster-name", try(module.eks[0].cluster_name, "none"), "--region", var.aws_region]
  }
}
