output "manifest_env" {
  value = merge({ for name, workload in local.workloads : name => lookup(workload, "env", {}) }, { temporal-schema = local.database_env })
}

output "secrets" {
  value = { for name, workload in local.workloads : name => lookup(workload, "secrets", {}) }
}

output "service_types" {
  value = concat([for service in kubernetes_service_v1.temporal : service.spec[0].type], [kubernetes_service_v1.agents_api.spec[0].type])
}

output "bedrock_policy" {
  value = local.bedrock_policy
}

output "database" {
  value = {
    publicly_accessible = aws_db_instance.temporal.publicly_accessible
    has_password        = nonsensitive(aws_db_instance.temporal.password != null)
    engine_version      = aws_db_instance.temporal.engine_version
    skip_final_snapshot = aws_db_instance.temporal.skip_final_snapshot
    encrypted           = aws_db_instance.temporal.storage_encrypted
  }
}

output "policies" {
  description = "Which workloads have a policy beyond reading their secrets"
  value       = [for name, workload in local.workloads : name if contains(keys(workload), "policy")]
}
