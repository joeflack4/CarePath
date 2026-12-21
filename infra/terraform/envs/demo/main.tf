# Demo Environment Configuration for CarePath

terraform {
  backend "s3" {
    # Backend configuration should be provided via backend config file
    # Example: terraform init -backend-config="backend.hcl"
  }
}

# The on/off switch for this deployment is in deploy/targets.json.
# While it's off, plan and apply fail here before anything changes. Destroy still works.
# Runs with -target skip this check, so the Makefile checks the switch too.
resource "terraform_data" "aws_switch" {
  lifecycle {
    precondition {
      condition     = jsondecode(file("${path.module}/../../../../deploy/targets.json")).aws.enabled
      error_message = "AWS is switched off in deploy/targets.json."
    }
  }
}

# Network Module
module "network" {
  source = "../../modules/network"

  name_prefix  = var.name_prefix
  vpc_cidr     = var.vpc_cidr
  az_count     = var.az_count
  cluster_name = var.cluster_name
}

# ECR Module
module "ecr" {
  source = "../../modules/ecr"
}

# EKS Module
module "eks" {
  source = "../../modules/eks"

  cluster_name       = var.cluster_name
  cluster_version    = var.cluster_version
  vpc_id             = module.network.vpc_id
  private_subnet_ids = module.network.private_subnet_ids
  public_subnet_ids  = module.network.public_subnet_ids

  node_instance_types = var.node_instance_types
  node_desired_size   = var.node_desired_size
  node_min_size       = var.node_min_size
  node_max_size       = var.node_max_size
  node_capacity_type  = var.node_capacity_type

  depends_on = [module.network]
}

# MongoDB: Using existing Atlas cluster via mongodb_uri variable
# No Terraform-managed Atlas resources needed

# App Module (Kubernetes Resources)
module "app" {
  source = "../../modules/app"

  namespace   = var.app_namespace
  environment = var.environment

  # MongoDB Configuration (uses existing Atlas cluster)
  mongodb_connection_string = var.mongodb_uri
  mongodb_db_name           = var.mongodb_database_name

  # Docker Images - use ECR repository URLs with :latest tag
  db_api_image   = "${module.ecr.db_api_repo_url}:latest"
  chat_api_image = "${module.ecr.chat_api_repo_url}:latest"
  apps_image     = "${module.ecr.apps_repo_url}:latest"

  # Replica Configuration
  db_api_replicas   = var.db_api_replicas
  chat_api_replicas = var.chat_api_replicas

  # Chat API Resource Limits (for LLM deployment)
  chat_api_cpu_request    = var.chat_api_cpu_request
  chat_api_memory_request = var.chat_api_memory_request
  chat_api_cpu_limit      = var.chat_api_cpu_limit
  chat_api_memory_limit   = var.chat_api_memory_limit

  # HPA Configuration
  hpa_min_replicas           = var.hpa_min_replicas
  hpa_max_replicas           = var.hpa_max_replicas
  hpa_target_cpu_utilization = var.hpa_target_cpu_utilization

  # Application Configuration
  llm_mode    = var.llm_mode
  vector_mode = var.vector_mode
  log_level   = var.log_level

  # Service Exposure
  expose_db_api = var.expose_db_api
  frontend_url  = var.expose_frontend ? module.frontend[0].frontend_url : ""

  # LLM Model Cache PVC
  enable_model_cache_pvc   = var.enable_model_cache_pvc
  model_cache_storage_size = var.model_cache_storage_size

  # Hugging Face Inference API Configuration
  hf_api_token       = var.hf_api_token
  hf_qwen_model_id   = var.hf_qwen_model_id
  hf_timeout_seconds = var.hf_timeout_seconds
  hf_max_new_tokens  = var.hf_max_new_tokens
  hf_temperature     = var.hf_temperature

  depends_on = [module.eks]
}

# Frontend Module (S3 + CloudFront)
module "frontend" {
  source = "../../modules/frontend"
  count  = var.expose_frontend ? 1 : 0

  bucket_name = var.frontend_bucket_name
  environment = var.environment
}
