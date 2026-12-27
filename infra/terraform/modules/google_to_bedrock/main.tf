# Lets one Google service account (the Cloud Run app's or agent service's) call one Bedrock model, with no stored AWS key:
# its Google identity token is exchanged for this role for an hour (features/agents/bedrock.py). The role costs nothing.

data "aws_caller_identity" "current" {}

locals {
  audience    = "carepath-bedrock" # As AUDIENCE in features/agents/bedrock.py
  profile_arn = "arn:aws:bedrock:${var.bedrock_region}:${data.aws_caller_identity.current.account_id}:inference-profile/${var.bedrock_model}"
  model       = trimprefix(var.bedrock_model, "global.")
}

resource "aws_iam_role" "google" {
  name                 = "${var.name_prefix}-google-to-bedrock"
  max_session_duration = 3600

  # For a service account's token, AWS's "aud" is the token's azp (the account's id), and "oaud" is its audience
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = "accounts.google.com" }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = { StringEquals = {
        "accounts.google.com:aud"  = var.google_service_account_id
        "accounts.google.com:oaud" = local.audience
        "accounts.google.com:sub"  = var.google_service_account_id
      } }
    }]
  })
}

resource "aws_iam_role_policy" "bedrock" {
  name = "call-one-model"
  role = aws_iam_role.google.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = "bedrock:InvokeModel"
        Resource  = local.profile_arn
        Condition = { StringEquals = { "aws:RequestedRegion" = var.bedrock_region } }
      },
      {
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel"
        Resource = "arn:aws:bedrock:${var.bedrock_region}::foundation-model/${local.model}"
        Condition = { StringEquals = {
          "aws:RequestedRegion"         = var.bedrock_region
          "bedrock:InferenceProfileArn" = local.profile_arn
        } }
      },
      {
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel"
        Resource = "arn:aws:bedrock:::foundation-model/${local.model}"
        Condition = { StringEquals = {
          "aws:RequestedRegion"         = "unspecified"
          "bedrock:InferenceProfileArn" = local.profile_arn
        } }
      },
    ]
  })
}
