# EKS Module Outputs

output "cluster_id" {
  description = "ID of the EKS cluster"
  value       = aws_eks_cluster.main.id
}

output "cluster_name" {
  description = "Name of the EKS cluster"
  value       = aws_eks_cluster.main.name
}

# What runs on the cluster waits for this one: nodes, addons and all
output "ready_cluster_name" {
  description = "Name of the EKS cluster, once workloads can run on it"
  value       = aws_eks_cluster.main.name
  depends_on = [
    aws_eks_node_group.main, aws_eks_addon.ebs_csi_driver, aws_eks_addon.pod_identity, aws_eks_addon.vpc_cni,
    aws_eks_addon.metrics_server,
  ]
}

output "cluster_endpoint" {
  description = "Endpoint for EKS control plane"
  value       = aws_eks_cluster.main.endpoint
}

output "cluster_certificate_authority_data" {
  description = "Certificate authority data for the cluster"
  value       = aws_eks_cluster.main.certificate_authority[0].data
  sensitive   = true
}

output "cluster_security_group_id" {
  description = "Security group ID attached to the EKS cluster"
  value       = aws_security_group.cluster.id
}

output "node_group_id" {
  description = "ID of the EKS node group"
  value       = aws_eks_node_group.main.id
}

output "oidc_provider_arn" {
  description = "ARN of the OIDC provider for IRSA"
  value       = aws_iam_openid_connect_provider.cluster.arn
}

output "node_security_group_id" {
  description = "The security group that EKS puts on the managed nodes"
  value       = aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
}

output "node_autoscaling_group" {
  description = "The node group's autoscaling group, which the load balancer's targets follow"
  value       = aws_eks_node_group.main.resources[0].autoscaling_groups[0].name
}
