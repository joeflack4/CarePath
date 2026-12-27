output "manifest_env" {
  description = "The environment that each workload's manifest holds"
  value       = { for name, workload in local.workloads : name => workload.env }
}

output "secrets" {
  value = { for name, workload in local.workloads : name => workload.secrets }
}

output "service_types" {
  value = concat([for service in kubernetes_service_v1.public : service.spec[0].type], [for service in kubernetes_service_v1.mongo : service.spec[0].type])
}
