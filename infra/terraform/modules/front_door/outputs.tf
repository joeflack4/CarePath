output "url" {
  description = "The deployment's address"
  value       = "https://${aws_cloudfront_distribution.main.domain_name}"
}

output "distribution_id" {
  value = aws_cloudfront_distribution.main.id
}

output "page_bucket" {
  description = "Where the page's files go. Empty without a page"
  value       = var.frontend ? aws_s3_bucket.page[0].id : ""
}

output "paths" {
  description = "Which service gets each path"
  value       = [for behavior in local.behaviors : "${behavior.path} ${behavior.service}"]
}
