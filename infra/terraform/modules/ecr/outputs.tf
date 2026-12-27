output "repo_urls" {
  description = "Each image's repository address"
  value       = { for name, repository in aws_ecr_repository.service : name => repository.repository_url }
}
