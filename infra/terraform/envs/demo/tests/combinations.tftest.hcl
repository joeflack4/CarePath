# The choices of what runs on AWS, checked without an account: every provider is a mock. The data hub is off unless a run switches it on.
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

override_module {
  target = module.ingestion[0].module.password
  outputs = {
    value = "made-up"
  }
}

override_resource {
  target          = module.ingestion[0].aws_db_instance.hub
  override_during = plan
  values = {
    address = "hub-db.example"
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

# With the data hub off, as everywhere at first, nothing about it is made or changed
run "the_data_hub_is_off" {
  command = plan

  variables {
    ingestion_runs_on = "eks"
  }

  assert {
    condition = (length(module.ingestion) == 0 && toset(local.images) == toset(["db-api", "chat-api", "agents"]) &&
      !contains(keys(module.app[0].manifest_env["db-api"]), "HUB_URL") && !contains(keys(module.app[0].secrets["db-api"]), "HUB_APP_KEY") &&
    local.node_desired_size == 1 && local.node_max_size == 2)
    error_message = "Something of the data hub is there although it's off"
  }
}

run "app_agents_and_data_hub_on_aws" {
  command = plan

  variables {
    ingestion_runs_on = "eks"
    ingestion_enabled = true
  }

  assert {
    condition     = length(module.ingestion) == 1 && toset(local.images) == toset(["db-api", "chat-api", "agents", "hub", "hub-airflow"])
    error_message = "The data hub or its images are missing"
  }

  # One node can't hold it all. The sum is in main.tf's comment
  assert {
    condition     = local.node_desired_size == 2 && local.node_max_size == 3 && module.ingestion[0].memory_requests_mib == 3840
    error_message = "Too few nodes, or the pods ask for another amount than main.tf counts with"
  }

  assert {
    condition = (module.app[0].manifest_env["db-api"].HUB_URL == "http://hub.carepath-demo.svc.cluster.local:8010" &&
      module.app[0].manifest_env["db-api"].HUB_MINUTES_PER_DAY == "0" &&
      module.app[0].secrets["db-api"]["HUB_APP_KEY"] == module.ingestion[0].secrets["hub"]["HUB_APP_KEY"] &&
    module.app[0].secrets["db-api"]["HUB_APP_KEY"] == "/carepath/demo/shared/HUB_APP_KEY")
    error_message = "The app can't reach the hub, or they have different keys"
  }

  assert {
    condition = alltrue(flatten([
      for env in values(module.ingestion[0].manifest_env) : [
        for name in keys(env) : !contains(["HUB_APP_KEY", "HUB_DATABASE_URL", "HUB_AIRFLOW_DATABASE_URL", "HUB_AIRFLOW_JWT_SECRET", "HUB_AIRFLOW_PASSWORD", "PGPASSWORD", "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"], name)
      ]
    ]))
    error_message = "A secret is in a manifest's environment"
  }

  # Only the job that makes the databases reads the master password, and each side only its own database's
  assert {
    condition = (!anytrue([for name, secrets in module.ingestion[0].secrets : contains(keys(secrets), "INGESTION_DB_PASSWORD") if name != "ingestion-db-init"]) &&
    !contains(keys(module.ingestion[0].secrets["hub"]), "AIRFLOW_DB_PASSWORD"))
    error_message = "A pod reads a password that isn't its own"
  }

  assert {
    condition = (module.ingestion[0].manifest_env["hub"].HUB_KAFKA == "kafka.carepath-demo.svc.cluster.local:9092" &&
      module.ingestion[0].manifest_env["airflow-triggerer"].HUB_KAFKA == module.ingestion[0].manifest_env["hub"].HUB_KAFKA &&
      module.ingestion[0].manifest_env["hub"].HUB_KAFKA_KEEPS == "true" && module.ingestion[0].manifest_env["hub"].HUB_MLLP_PORT == "0" &&
    module.ingestion[0].manifest_env["hub"].PGSSLMODE == "verify-full")
    error_message = "The hub's settings are wrong"
  }

  assert {
    condition = (strcontains(module.ingestion[0].commands["airflow-scheduler"], "start.py scheduler") &&
      strcontains(module.ingestion[0].commands["airflow-dag-processor"], "start.py dag-processor") &&
      strcontains(module.ingestion[0].commands["hub"], "--port 8010") &&
    strcontains(module.ingestion[0].commands["hub"], "sslmode=verify-full"))
    error_message = "A part is started wrongly"
  }

  # Nothing gets in unless a rule says so
  assert {
    condition = (join(",", module.ingestion[0].network_policies["hub"].from) == "db-api" &&
      join(",", module.ingestion[0].network_policies["hub"].ports) == "8010" &&
      join(",", sort(module.ingestion[0].network_policies["kafka"].from)) == "airflow-api-server,airflow-dag-processor,airflow-scheduler,airflow-triggerer,hub" &&
      join(",", module.ingestion[0].network_policies["airflow-api-server"].from) == "hub" &&
    alltrue([for app in module.ingestion[0].network_policies["airflow"].from : startswith(app, "airflow-")]))
    error_message = "Someone may connect who shouldn't"
  }

  assert {
    condition = (!module.ingestion[0].database.publicly_accessible && !module.ingestion[0].database.has_password && module.ingestion[0].database.encrypted &&
    module.ingestion[0].database.instance_class == "db.t4g.micro" && module.ingestion[0].database.skip_final_snapshot)
    error_message = "The database is public, its password is in the state, or destroy would leave something"
  }

  assert {
    condition = (module.ingestion[0].disk.reclaim_policy == "Delete" &&
    contains(values(module.ingestion[0].disk.parameters), "Project=CarePath"))
    error_message = "Kafka's disk would be left behind, or not known as CarePath's"
  }

  assert {
    condition = (alltrue([for type in module.ingestion[0].service_types : type == "ClusterIP"]) &&
    !anytrue([for path in module.front_door[0].paths : strcontains(path, "hub")]))
    error_message = "Something of the data hub is public"
  }
}

run "app_and_data_hub_on_aws_agents_on_cloud_run" {
  command = plan

  variables {
    agents_run_on     = "cloudrun"
    agent_service_url = "https://agents.example.com"
    ingestion_runs_on = "eks"
    ingestion_enabled = true
  }

  assert {
    condition     = length(module.ingestion) == 1 && length(module.app) == 1 && length(module.agents) == 0 && local.node_desired_size == 2
    error_message = "Wrong parts"
  }
}

# Reached only through kubectl (make aws-tunnel): no front door, with or without a public address
run "data_hub_alone_on_aws" {
  command = plan

  variables {
    app_runs_on       = "cloudrun"
    agents_run_on     = "cloudrun"
    ingestion_runs_on = "eks"
    ingestion_enabled = true
  }

  assert {
    condition = (length(module.ingestion) == 1 && length(module.eks) == 1 && length(module.network) == 1 && length(module.front_door) == 0 &&
    length(module.app) == 0 && length(module.agents) == 0 && join(",", local.images) == "hub,hub-airflow" && output.url == "" && local.node_desired_size == 2)
    error_message = "Wrong parts"
  }
}

run "node_counts_that_are_set_win" {
  command = plan

  variables {
    ingestion_runs_on = "eks"
    ingestion_enabled = true
    node_desired_size = 1
    node_max_size     = 1
  }

  assert {
    condition     = local.node_desired_size == 1 && local.node_max_size == 1
    error_message = "The counts in the variables don't count"
  }
}

run "data_hub_on_cloud_run_makes_nothing_here" {
  command = plan

  variables {
    app_runs_on       = "cloudrun"
    agents_run_on     = "cloudrun"
    ingestion_enabled = true
  }

  assert {
    condition     = length(module.eks) == 0 && length(module.ingestion) == 0 && length(terraform_data.aws_switch) == 0
    error_message = "Something is made on AWS although nothing runs there"
  }
}

run "data_hub_on_eks_with_only_the_agents_is_refused" {
  command = plan

  variables {
    app_runs_on       = "cloudrun"
    app_tools_url     = "https://app.example.com/agent-tools"
    ingestion_runs_on = "eks"
    ingestion_enabled = true
  }

  expect_failures = [terraform_data.aws_switch]
}

run "data_hub_on_cloud_run_with_the_app_on_eks_is_refused" {
  command = plan

  variables {
    ingestion_enabled = true
  }

  expect_failures = [terraform_data.aws_switch]
}

run "data_hub_alone_needs_the_region_certificates" {
  command = plan

  variables {
    app_runs_on       = "cloudrun"
    agents_run_on     = "cloudrun"
    ingestion_runs_on = "eks"
    ingestion_enabled = true
    aws_region        = "eu-west-1"
  }

  expect_failures = [terraform_data.aws_switch]
}
