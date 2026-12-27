output "runs_on" {
  value = { app = local.app_runs_on, agents = local.agents_run_on, ingestion = local.ingestion_runs_on }
}

output "url" {
  description = "The deployment's address on AWS. Empty if nothing is there"
  value       = try(module.front_door[0].url, "")
}

output "app_on_aws_url" {
  description = "The app's address, if it's on EKS. For APP_ON_AWS_URL (scripts/cloudrun.sh)"
  value       = local.app_on_aws ? try(module.front_door[0].url, "") : ""
}

output "aws_agents_url" {
  description = "For AWS_AGENTS_URL, with the app on Cloud Run and the agents on AWS"
  value       = local.agents_on_aws && !local.app_on_aws ? try("${module.front_door[0].url}/agents-service", "") : ""
}

output "page_bucket" {
  value = try(module.front_door[0].page_bucket, "")
}

output "distribution_id" {
  value = try(module.front_door[0].distribution_id, "")
}

output "repo_urls" {
  value = try(module.ecr[0].repo_urls, {})
}

output "eks_cluster_name" {
  value = try(module.eks[0].cluster_name, "")
}

output "app_namespace" {
  value = var.app_namespace
}

output "google_to_bedrock_role_arn" {
  value = try(module.google_to_bedrock[0].role_arn, "")
}
