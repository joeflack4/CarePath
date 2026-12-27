output "hub_url" {
  description = "The hub's address inside the cluster"
  value       = local.hub_url
}

output "manifest_env" {
  value = merge({ for name, workload in local.workloads : name => lookup(workload, "env", {}) }, { ingestion-db-init = local.database_env })
}

output "commands" {
  value = { for name, workload in local.workloads : name => join(" ", coalesce(lookup(workload, "command", null), [])) }
}

output "secrets" {
  value = { for name, workload in local.workloads : name => lookup(workload, "secrets", {}) }
}

output "memory_requests_mib" {
  description = "What the pods of the data hub ask for, all together"
  value       = sum([for name, workload in local.workloads : tonumber(trimsuffix(lookup(workload, "memory", "256Mi"), "Mi")) if !lookup(workload, "identity_only", false)])
}

output "service_types" {
  value = [for service in kubernetes_service_v1.hub : service.spec[0].type]
}

output "network_policies" {
  description = "Who may connect to what: the pods, and the apps that may reach each, with the ports"
  value = {
    for name, policy in local.policies : name => { to = policy.to, from = policy.from, ports = policy.ports }
  }
}

output "database" {
  value = {
    publicly_accessible = aws_db_instance.hub.publicly_accessible
    has_password        = nonsensitive(aws_db_instance.hub.password != null)
    instance_class      = aws_db_instance.hub.instance_class
    skip_final_snapshot = aws_db_instance.hub.skip_final_snapshot
    encrypted           = aws_db_instance.hub.storage_encrypted
  }
}

output "disk" {
  value = {
    reclaim_policy = kubernetes_storage_class_v1.kafka.reclaim_policy
    parameters     = kubernetes_storage_class_v1.kafka.parameters
  }
}
