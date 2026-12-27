# Demo Environment: what of CarePath runs on AWS.
#
# The `aws` deployment in deploy/targets.json has three choices (runs_on):
#   app       cloudrun | eks    the pages, chat and data
#   agents    cloudrun | aws    what runs the agent's cases
#   ingestion cloudrun | eks    the data hub, only if ingestion.enabled
# The network and the cluster are made if any of them is on AWS, and the front door if the app or the agents are. None: nothing is made.
# Before a choice is taken off AWS while it runs, take it all down ("make aws-down").

terraform {
  backend "s3" {
    # Backend configuration should be provided via backend config file
    # Example: terraform init -backend-config="backend.hcl"
  }
}

locals {
  root       = "${path.module}/../../../.."
  deployment = "aws"
  target     = jsondecode(file(coalesce(var.targets_file, "${local.root}/deploy/targets.json")))[local.deployment]

  app_runs_on   = coalesce(var.app_runs_on, try(local.target.runs_on.app, "cloudrun"))
  agents_run_on = coalesce(var.agents_run_on, try(local.target.runs_on.agents, "cloudrun"))
  mongodb       = coalesce(var.mongodb, try(local.target.mongodb, "in_cluster"))

  ingestion_runs_on = coalesce(var.ingestion_runs_on, try(local.target.runs_on.ingestion, "cloudrun"))
  ingestion_enabled = coalesce(var.ingestion_enabled, try(local.target.ingestion.enabled, false))

  app_on_aws    = local.app_runs_on == "eks"
  agents_on_aws = local.agents_run_on == "aws"
  hub_on_aws    = local.ingestion_enabled && local.ingestion_runs_on == "eks"
  on_aws        = local.app_on_aws || local.agents_on_aws || local.hub_on_aws

  # Memory that the pods ask for, in Mi. The nodes' own pods (DNS, network, disks, metrics) take about 1200Mi more, and a t3.large
  # has about 7000Mi for pods.
  #   app                    768   db-api, chat-api, mongo: 256 each
  #   agents                1088   temporal 512, temporal-ui 64, agents-api 256, agents-worker 256
  #   data hub              3840   kafka 1024, hub 256, api-server 768, scheduler 1024, dag-processor 384, triggerer 384
  #   data hub alone        3840   + 1200 = 5040
  #   app and data hub      4608   + 1200 = 5808
  #   app, agents and hub   5696   + 1200 = 6896: too close for one node, with no room for a new pod beside the old one.
  # So with the hub there are two nodes, about 14000Mi in all, and room for a third
  node_desired_size = coalesce(var.node_desired_size, local.hub_on_aws ? 2 : 1)
  node_max_size     = coalesce(var.node_max_size, local.hub_on_aws ? 3 : 2)

  # The APIs get the deployment's settings, such as its limits. Where the data lives is set by the module
  app_env = { for name, value in try(local.target.env, {}) : name => value if !contains(["DATA_STORE", "ENVIRONMENT"], name) }
  # As scripts/aws_secrets.py: the chat needs a Hugging Face token unless its model is the mock
  chat_uses_hugging_face = try(local.target.env.DEFAULT_LLM_MODE, "hosted") != "mock"

  # Names only, never values
  secret_list = jsondecode(file("${local.root}/deploy/aws-secrets.json"))
  secrets = {
    for service, settings in local.secret_list.services : service => {
      for setting, path in settings : setting => "${local.secret_list.prefix}/${path}"
      if !(setting == "HF_API_TOKEN" && !local.chat_uses_hugging_face) && !(setting == "HUB_APP_KEY" && !local.hub_on_aws)
    }
  }

  images = concat(local.app_on_aws ? ["db-api", "chat-api"] : [], local.agents_on_aws ? ["agents"] : [], local.hub_on_aws ? ["hub", "hub-airflow"] : [])

  # Inside the cluster if both are on AWS, else through the other side's public address
  agent_service_url = local.agents_on_aws ? "http://agents-api.${var.app_namespace}.svc.cluster.local:8003" : var.agent_service_url
  tools_url         = local.app_on_aws ? "http://db-api-service.${var.app_namespace}.svc.cluster.local:8001/agent-tools" : var.app_tools_url

  # What the front door reaches, each on a fixed port of the nodes
  services = { for name, service in {
    "db-api"   = { port = 8001, node_port = 30001, health_path = "/health", on = local.app_on_aws }
    "chat-api" = { port = 8002, node_port = 30002, health_path = "/health", on = local.app_on_aws }
    # Public only for an app on Cloud Run. With the app on EKS, its database API calls it inside the cluster
    "agents-api" = { port = 8003, node_port = 30003, health_path = "/api/health", on = local.agents_on_aws && !local.app_on_aws }
  } : name => { port = service.port, node_port = service.node_port, health_path = service.health_path } if service.on }
}

# The on/off switch for this deployment is in deploy/targets.json.
# While it's off, plan and apply fail here before anything changes. Destroy still works.
# Runs with -target skip this check, so the Makefile checks the switch too.
resource "terraform_data" "aws_switch" {
  count = local.on_aws || var.google_to_bedrock_service_account_id != "" ? 1 : 0

  lifecycle {
    precondition {
      condition     = local.target.enabled
      error_message = "AWS is switched off in deploy/targets.json."
    }
    precondition {
      condition = (contains(["cloudrun", "eks"], local.app_runs_on) && contains(["cloudrun", "aws"], local.agents_run_on) &&
      contains(["cloudrun", "eks"], local.ingestion_runs_on))
      error_message = "runs_on.app and runs_on.ingestion are cloudrun or eks, and runs_on.agents is cloudrun or aws."
    }
    precondition {
      condition     = !local.hub_on_aws || local.app_on_aws || !local.agents_on_aws
      error_message = "The data hub on EKS goes with the app on EKS, or alone, with the app and the agents both on Cloud Run."
    }
    precondition {
      condition     = !(local.ingestion_enabled && local.ingestion_runs_on == "cloudrun" && local.app_on_aws)
      error_message = "The data hub on Cloud Run lets in only the app's Google identity. With the app on EKS, set runs_on.ingestion to eks."
    }
    precondition {
      condition     = !(local.agents_on_aws || local.hub_on_aws) || fileexists("${local.root}/infra/terraform/modules/agents/${var.aws_region}-bundle.pem")
      error_message = "No RDS root certificates for ${var.aws_region}. Put https://truststore.pki.rds.amazonaws.com/${var.aws_region}/${var.aws_region}-bundle.pem into infra/terraform/modules/agents/."
    }
    precondition {
      condition     = !local.agents_on_aws || local.app_on_aws || startswith(var.app_tools_url, "https://")
      error_message = "With the app on Cloud Run and the agents on AWS, set app_tools_url to the app's https address ending in /agent-tools."
    }
    precondition {
      condition     = var.public_address || local.app_on_aws == local.agents_on_aws
      error_message = "With one part on Cloud Run, the parts reach each other over the internet, so public_address must be true."
    }
    precondition {
      condition     = !local.app_on_aws || local.agents_on_aws || startswith(var.agent_service_url, "https://")
      error_message = "With the app on EKS and the agents on Cloud Run, set agent_service_url to the agent service's https address."
    }
  }
}

module "network" {
  source = "../../modules/network"
  count  = local.on_aws ? 1 : 0

  name_prefix        = var.name_prefix
  vpc_cidr           = var.vpc_cidr
  az_count           = var.az_count
  cluster_name       = var.cluster_name
  single_nat_gateway = var.single_nat_gateway
}

module "ecr" {
  source = "../../modules/ecr"
  count  = local.on_aws ? 1 : 0

  names = local.images
}

module "eks" {
  source = "../../modules/eks"
  count  = local.on_aws ? 1 : 0

  cluster_name       = var.cluster_name
  cluster_version    = var.cluster_version
  vpc_id             = module.network[0].vpc_id
  private_subnet_ids = module.network[0].private_subnet_ids
  public_subnet_ids  = module.network[0].public_subnet_ids
  admin_cidrs        = var.admin_cidrs

  node_instance_types = var.node_instance_types
  node_desired_size   = local.node_desired_size
  node_min_size       = var.node_min_size
  node_max_size       = local.node_max_size
  node_capacity_type  = var.node_capacity_type

  depends_on = [module.network]
}

resource "kubernetes_namespace_v1" "carepath" {
  count = local.on_aws ? 1 : 0

  metadata {
    name   = var.app_namespace
    labels = { name = var.app_namespace, environment = var.environment }
  }

  depends_on = [module.eks]
}

module "app" {
  source = "../../modules/app"
  count  = local.app_on_aws ? 1 : 0

  namespace    = kubernetes_namespace_v1.carepath[0].metadata[0].name
  cluster_name = module.eks[0].ready_cluster_name
  aws_region   = var.aws_region

  db_api_image   = "${module.ecr[0].repo_urls["db-api"]}:${var.image_tag}"
  chat_api_image = "${module.ecr[0].repo_urls["chat-api"]}:${var.image_tag}"
  secrets        = local.secrets
  # The load balancer hides that callers use HTTPS, so the app is told its address: the session cookie is then Secure
  app_env           = merge(local.app_env, { APP_URL = module.front_door[0].url })
  mongodb           = local.mongodb
  agent_service_url = local.agent_service_url
  hub_url           = local.hub_on_aws ? module.ingestion[0].hub_url : ""
  disk_tags         = { Project = "CarePath", Deployment = local.deployment }
}

module "agents" {
  source = "../../modules/agents"
  count  = local.agents_on_aws ? 1 : 0

  providers = { aws = aws, aws.parameters = aws.parameters, kubernetes = kubernetes }

  name_prefix            = var.name_prefix
  namespace              = kubernetes_namespace_v1.carepath[0].metadata[0].name
  cluster_name           = module.eks[0].ready_cluster_name
  aws_region             = var.aws_region
  vpc_id                 = module.network[0].vpc_id
  vpc_cidr               = var.vpc_cidr
  private_subnet_ids     = module.network[0].private_subnet_ids
  node_security_group_id = module.eks[0].node_security_group_id

  agents_image        = "${module.ecr[0].repo_urls["agents"]}:${var.image_tag}"
  public              = !local.app_on_aws
  secrets             = local.secrets
  tools_url           = local.tools_url
  bedrock_model       = var.bedrock_model
  bedrock_region      = coalesce(var.bedrock_region, var.aws_region)
  deletion_protection = var.deletion_protection
}

module "ingestion" {
  source = "../../modules/ingestion"
  count  = local.hub_on_aws ? 1 : 0

  providers = { aws = aws, aws.parameters = aws.parameters, kubernetes = kubernetes }

  name_prefix            = var.name_prefix
  namespace              = kubernetes_namespace_v1.carepath[0].metadata[0].name
  cluster_name           = module.eks[0].ready_cluster_name
  aws_region             = var.aws_region
  vpc_id                 = module.network[0].vpc_id
  private_subnet_ids     = module.network[0].private_subnet_ids
  node_security_group_id = module.eks[0].node_security_group_id

  hub_image           = "${module.ecr[0].repo_urls["hub"]}:${var.image_tag}"
  airflow_image       = "${module.ecr[0].repo_urls["hub-airflow"]}:${var.image_tag}"
  secrets             = local.secrets
  hub_env             = try(local.target.ingestion.env, {})
  disk_tags           = { Project = "CarePath", Deployment = local.deployment }
  deletion_protection = var.deletion_protection
}

# Nothing of the data hub is public, so alone it needs no front door (make aws-tunnel)
module "front_door" {
  source = "../../modules/front_door"
  count  = local.app_on_aws || local.agents_on_aws ? 1 : 0

  name_prefix            = var.name_prefix
  services               = local.services
  frontend               = local.app_on_aws
  agent_callbacks        = local.app_on_aws && !local.agents_on_aws # The agent service on Cloud Run calls back
  public                 = var.public_address
  vpc_id                 = module.network[0].vpc_id
  private_subnet_ids     = module.network[0].private_subnet_ids
  node_security_group_id = module.eks[0].node_security_group_id
  node_autoscaling_group = module.eks[0].node_autoscaling_group
  # No depends_on here: it would put off reading CloudFront's policies until the apply, and then the plan for the distribution
  # fails ("inconsistent final plan"). What this module needs first is behind the network's outputs
}

# Optional: a role for the Cloud Run side to call Bedrock without stored keys. Free, and needs no cluster
module "google_to_bedrock" {
  source = "../../modules/google_to_bedrock"
  count  = var.google_to_bedrock_service_account_id != "" ? 1 : 0

  name_prefix               = var.name_prefix
  google_service_account_id = var.google_to_bedrock_service_account_id
  bedrock_model             = var.bedrock_model
  bedrock_region            = coalesce(var.bedrock_region, var.aws_region)
}
