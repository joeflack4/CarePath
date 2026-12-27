# The four choices of what runs on AWS, checked without an account: every provider is a mock.
#   terraform init -backend=false && terraform test

mock_provider "aws" {
  override_during = plan
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_data "aws_availability_zones" {
    defaults = {
      names = ["us-east-1a", "us-east-1b"]
    }
  }
  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/mock"
    }
  }
}

# Real, with made-up keys and every check of them off. It's never asked anything: its one module is stood in for below
provider "aws" {
  alias                       = "parameters"
  region                      = "us-east-1"
  access_key                  = "made-up"
  secret_key                  = "made-up"
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  skip_region_validation      = true
}

mock_provider "kubernetes" {
  override_during = plan
}

mock_provider "time" {}

mock_provider "tls" {}

variables {
  google_to_bedrock_service_account_id = "" # Whatever is in this computer's terraform.tfvars
  aws_account_id                       = "123456789012"
  admin_cidrs                          = ["203.0.113.7/32"]
  targets_file                         = "./tests/fixtures/targets.json" # A copy with the switch on
}

# Mock providers can't stand in for an ephemeral resource, so the module that reads the password is stood in for
override_module {
  target = module.agents[0].module.password
  outputs = {
    value = "made-up"
  }
}

override_resource {
  target          = module.eks[0].aws_eks_node_group.main
  override_during = plan
  values = {
    resources = [{ autoscaling_groups = [{ name = "made-up" }], remote_access_security_group_id = "" }]
  }
}

override_resource {
  target          = module.eks[0].aws_eks_cluster.main
  override_during = plan
  values = {
    certificate_authority = [{ data = "bWFkZS11cA==" }]
    identity              = [{ oidc = [{ issuer = "https://oidc.example/id" }] }]
    vpc_config            = { cluster_security_group_id = "sg-nodes" }
  }
}

run "app_and_agents_on_cloud_run_make_nothing" {
  command = plan

  variables {
    app_runs_on   = "cloudrun"
    agents_run_on = "cloudrun"
  }

  assert {
    condition = (length(module.network) + length(module.eks) + length(module.ecr) + length(module.app) + length(module.agents) +
    length(module.front_door) + length(module.google_to_bedrock) + length(terraform_data.aws_switch) + length(kubernetes_namespace_v1.carepath)) == 0
    error_message = "Something is made on AWS although nothing runs there"
  }
}

run "app_and_agents_on_aws" {
  command = plan

  assert {
    condition     = length(module.network) == 1 && length(module.eks) == 1 && length(module.app) == 1 && length(module.agents) == 1 && length(module.front_door) == 1
    error_message = "A part is missing"
  }

  assert {
    condition     = toset(local.images) == toset(["db-api", "chat-api", "agents"])
    error_message = "Wrong image registries"
  }

  assert {
    condition     = !contains(concat(module.app[0].service_types, module.agents[0].service_types), "LoadBalancer")
    error_message = "A Kubernetes LoadBalancer would leave a load balancer behind that Terraform doesn't know"
  }

  assert {
    condition = alltrue(flatten([
      for env in concat(values(module.app[0].manifest_env), values(module.agents[0].manifest_env)) : [
        for name in keys(env) : !contains(["SERVICE_TOKEN", "MONGODB_URI", "HF_API_TOKEN", "AGENTS_APP_KEY", "AGENTS_PASS_KEY",
        "AGENT_SERVICE_APP_KEY", "AGENT_SERVICE_PASS_KEY", "POSTGRES_PWD", "MONGO_INITDB_ROOT_PASSWORD"], name)
      ]
    ]))
    error_message = "A secret is in a manifest's environment"
  }

  # One parameter for both sides of each key
  assert {
    condition = (module.app[0].secrets["db-api"]["AGENT_SERVICE_APP_KEY"] == module.agents[0].secrets["agents-api"]["AGENTS_APP_KEY"] &&
      module.app[0].secrets["db-api"]["AGENT_SERVICE_PASS_KEY"] == module.agents[0].secrets["agents-worker"]["AGENTS_PASS_KEY"] &&
    module.app[0].secrets["db-api"]["AGENT_SERVICE_APP_KEY"] == "/carepath/demo/shared/AGENTS_APP_KEY")
    error_message = "The app and the agent service would have different keys"
  }

  assert {
    condition = (module.app[0].manifest_env["db-api"].AGENT_SERVICE_URL == "http://agents-api.carepath-demo.svc.cluster.local:8003" &&
    module.agents[0].manifest_env["agents-worker"].AGENTS_TOOLS_URL == "http://db-api-service.carepath-demo.svc.cluster.local:8001/agent-tools")
    error_message = "The two don't reach each other inside the cluster"
  }

  assert {
    condition     = !module.agents[0].database.publicly_accessible && !module.agents[0].database.has_password && module.agents[0].database.encrypted
    error_message = "The database is public, or its password is in the state"
  }

  # Only the worker, and only the one model, by AWS's three statements for a global profile
  assert {
    condition     = module.agents[0].policies == ["agents-worker"]
    error_message = "Something else than the worker may do more than read its secrets"
  }

  assert {
    condition = toset([for statement in jsondecode(module.agents[0].bedrock_policy).Statement : "${statement.Action} ${statement.Resource}"]) == toset([
      "bedrock:InvokeModel arn:aws:bedrock:us-east-1:123456789012:inference-profile/global.amazon.nova-2-lite-v1:0",
      "bedrock:InvokeModel arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-2-lite-v1:0",
      "bedrock:InvokeModel arn:aws:bedrock:::foundation-model/amazon.nova-2-lite-v1:0",
    ])
    error_message = "The worker may call another model, or more than call it"
  }

  # Both sides are in the cluster, so neither the agents' service nor their way back into the app is public
  assert {
    condition = join(",", module.front_door[0].paths) == join(",", [
      "/api/triage* chat-api", "/api/llm-modes chat-api", "/api/* db-api", "/fhir/* db-api", "/growth-chart/* db-api",
    ]) && !contains(keys(local.services), "agents-api") && join(",", module.agents[0].service_types) == "ClusterIP,ClusterIP,ClusterIP"
    error_message = "A path or a port is public that nothing outside needs"
  }
}

# The other model that the code is tried with: the permissions follow the name
run "another_model_gets_the_same_three_permissions" {
  command = plan

  variables {
    bedrock_model = "global.anthropic.claude-haiku-5-5"
  }

  assert {
    condition = toset([for statement in jsondecode(module.agents[0].bedrock_policy).Statement : "${statement.Action} ${statement.Resource}"]) == toset([
      "bedrock:InvokeModel arn:aws:bedrock:us-east-1:123456789012:inference-profile/global.anthropic.claude-haiku-5-5",
      "bedrock:InvokeModel arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-haiku-5-5",
      "bedrock:InvokeModel arn:aws:bedrock:::foundation-model/anthropic.claude-haiku-5-5",
    ])
    error_message = "The worker may call another model than the chosen one"
  }
}

run "app_on_aws_agents_on_cloud_run" {
  command = plan

  variables {
    agents_run_on     = "cloudrun"
    agent_service_url = "https://agents.example.com"
  }

  assert {
    condition     = length(module.app) == 1 && length(module.agents) == 0 && length(module.front_door) == 1
    error_message = "Wrong parts"
  }

  assert {
    condition     = toset(local.images) == toset(["db-api", "chat-api"]) && !anytrue([for path in module.front_door[0].paths : strcontains(path, "agents")])
    error_message = "Something of the agents is on AWS"
  }

  assert {
    condition     = contains(module.front_door[0].paths, "/agent-tools/* db-api") && contains(module.front_door[0].paths, "/agent-model/* db-api")
    error_message = "The agent service on Cloud Run couldn't call back"
  }

  assert {
    condition     = module.app[0].manifest_env["db-api"].AGENT_SERVICE_URL == "https://agents.example.com"
    error_message = "The app doesn't know where the agent service is"
  }
}

run "agents_on_aws_app_on_cloud_run" {
  command = plan

  variables {
    app_runs_on   = "cloudrun"
    app_tools_url = "https://app.example.com/agent-tools"
  }

  assert {
    condition     = length(module.app) == 0 && length(module.agents) == 1 && length(module.eks) == 1 && length(module.front_door) == 1
    error_message = "Wrong parts"
  }

  assert {
    condition     = join(",", local.images) == "agents" && join(",", module.front_door[0].paths) == "/agents-service/* agents-api" && module.front_door[0].page_bucket == ""
    error_message = "Something of the app is on AWS"
  }

  assert {
    condition     = module.agents[0].manifest_env["agents-api"].AGENTS_TOOLS_URL == "https://app.example.com/agent-tools"
    error_message = "The agents don't call the app on Cloud Run"
  }
}

run "the_mixed_choices_need_the_other_sides_address" {
  command = plan

  variables {
    app_runs_on = "cloudrun"
  }

  expect_failures = [terraform_data.aws_switch]
}

# For an AWS account that may not use CloudFront yet. Then nothing is reachable from the internet
run "without_a_public_address" {
  command = plan

  variables {
    public_address = false
  }

  assert {
    condition     = output.distribution_id == "" && output.url == "http://localhost:8090" && module.app[0].manifest_env["db-api"].APP_URL == output.url
    error_message = "It has a public address, or the app thinks so"
  }
}

run "the_mixed_choices_need_a_public_address" {
  command = plan

  variables {
    agents_run_on     = "cloudrun"
    agent_service_url = "https://agents.example.com"
    public_address    = false
  }

  expect_failures = [terraform_data.aws_switch]
}

run "a_region_without_certificates_is_refused" {
  command = plan

  variables {
    aws_region = "eu-west-1"
  }

  expect_failures = [terraform_data.aws_switch]
}

# The real deploy/targets.json: its switch is off
run "switched_off" {
  command = plan

  variables {
    targets_file = null
  }

  expect_failures = [terraform_data.aws_switch]
}
