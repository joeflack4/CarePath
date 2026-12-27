output "service_accounts" {
  description = "Each workload's service account, once its role has reached the cluster"
  value       = { for name, account in kubernetes_service_account_v1.workload : name => account.metadata[0].name }
  depends_on  = [time_sleep.pod_identity]
}

output "secrets_dir" {
  value = local.secrets_dir
}

output "secrets_init_env" {
  value = local.secrets_init_env
}

output "secrets_init_image" {
  value = var.secrets_init_image
}
