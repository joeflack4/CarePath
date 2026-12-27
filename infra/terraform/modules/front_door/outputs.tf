output "url" {
  description = "The deployment's address. Without a public one, that of the private tunnel (scripts/aws_tunnel.py)"
  value       = var.public ? "https://${aws_cloudfront_distribution.main[0].domain_name}" : "http://localhost:8090"
}

output "distribution_id" {
  value = var.public ? aws_cloudfront_distribution.main[0].id : ""
}

output "page_bucket" {
  description = "Where the page's files go. Empty without a page"
  value       = var.frontend ? aws_s3_bucket.page[0].id : ""
}

output "paths" {
  description = "Which service gets each path"
  value       = [for behavior in local.behaviors : "${behavior.path} ${behavior.service}"]
}
