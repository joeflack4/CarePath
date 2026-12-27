output "role_arn" {
  description = "For BEDROCK_ROLE_ARN on Cloud Run"
  value       = aws_iam_role.google.arn
}
