# What the app module would create for the secrets, checked without an account: every provider is a mock.
#   terraform init -backend=false && terraform test

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/mock"
    }
  }
}

mock_provider "kubernetes" {}

mock_provider "time" {}

variables {
  environment    = "demo"
  cluster_name   = "test-cluster"
  aws_region     = "us-east-1"
  db_api_image   = "db-api:test"
  chat_api_image = "chat-api:test"
  hf_chat_model  = "test-model"
}

run "each_service_reads_only_its_own_secrets" {
  command = plan

  module {
    source = "../../modules/app"
  }

  assert {
    condition = toset(jsondecode(aws_iam_role_policy.read_secrets["db-api"].policy).Statement[0].Resource) == toset([
      "arn:aws:ssm:us-east-1:123456789012:parameter/carepath/demo/shared/SERVICE_TOKEN",
      "arn:aws:ssm:us-east-1:123456789012:parameter/carepath/demo/db-api/MONGODB_URI",
    ])
    error_message = "db-api may read other parameters than its own"
  }

  assert {
    condition = toset(jsondecode(aws_iam_role_policy.read_secrets["chat-api"].policy).Statement[0].Resource) == toset([
      "arn:aws:ssm:us-east-1:123456789012:parameter/carepath/demo/shared/SERVICE_TOKEN",
      "arn:aws:ssm:us-east-1:123456789012:parameter/carepath/demo/chat-api/HF_API_TOKEN",
    ])
    error_message = "chat-api may read other parameters than its own"
  }

  assert {
    condition = alltrue([
      for service, role in aws_iam_role.service :
      jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["aws:RequestTag/kubernetes-service-account"] == service
    ])
    error_message = "A role could be taken by another service account"
  }

  assert {
    condition = alltrue([
      for deployment in [kubernetes_deployment.db_api, kubernetes_deployment.chat_api] : (
        deployment.spec[0].template[0].spec[0].service_account_name == deployment.metadata[0].name &&
        deployment.spec[0].template[0].spec[0].init_container[0].name == "read-secrets" &&
        one([for v in deployment.spec[0].template[0].spec[0].volume : v if v.name == "secrets"]).empty_dir[0].medium == "Memory"
      )
    ])
    error_message = "A service doesn't read its secrets into memory, as itself"
  }

  assert {
    condition = alltrue([
      for deployment in [kubernetes_deployment.db_api, kubernetes_deployment.chat_api] : length([
        for env in deployment.spec[0].template[0].spec[0].container[0].env : env.name
        if contains(["SERVICE_TOKEN", "MONGODB_URI", "HF_API_TOKEN"], env.name)
      ]) == 0
    ])
    error_message = "A secret is back in an environment variable of a manifest"
  }
}

run "pods_wait_for_their_identity" {
  command = plan

  module {
    source = "../../modules/app"
  }

  assert {
    condition     = time_sleep.pod_identity.create_duration == "30s"
    error_message = "The deployments don't wait for the Pod Identity associations"
  }
}
