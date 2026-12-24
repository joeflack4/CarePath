# The services' secrets are SecureString parameters in SSM Parameter Store. A person puts the values there
# (scripts/aws_secrets.py). Terraform knows only their names, which are in deploy/aws-secrets.json, so no value is
# ever in its state. Don't add an aws_ssm_parameter resource or data source here: either would copy the value into it.
#
# Each service has a Kubernetes service account, tied by EKS Pod Identity to a role that can read that service's
# parameters and nothing else. An init container reads them into files that the app takes its settings from.

locals {
  secrets = jsondecode(file("${path.module}/../../../../deploy/aws-secrets.json"))

  parameter_names = {
    for service, settings in local.secrets.services :
    service => { for setting, path in settings : setting => "${local.secrets.prefix}/${path}" }
  }

  secrets_dir = "/run/secrets/carepath"

  secrets_init_env = {
    for service, parameters in local.parameter_names : service => {
      SECRETS_DIR    = local.secrets_dir
      SSM_PARAMETERS = join(" ", [for setting, name in parameters : "${setting}=${name}"])
      AWS_REGION     = var.aws_region
      HOME           = "/tmp" # The CLI wants one it can write to
    }
  }
}

data "aws_caller_identity" "current" {}

resource "kubernetes_service_account" "service" {
  for_each = local.parameter_names

  metadata {
    name      = each.key
    namespace = kubernetes_namespace.carepath.metadata[0].name
  }

  # The services never call the Kubernetes API. Pod Identity brings its own token
  automount_service_account_token = false
}

resource "aws_iam_role" "service" {
  for_each = local.parameter_names

  name = "${var.cluster_name}-${each.key}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-name"           = var.cluster_name
          "aws:RequestTag/kubernetes-namespace"       = var.namespace
          "aws:RequestTag/kubernetes-service-account" = each.key
        }
      }
    }]
  })
}

# Exact names, no wildcard. The parameters use the account's AWS managed key (aws/ssm), whose own policy lets a
# caller decrypt through Parameter Store, so no KMS permission is given here
resource "aws_iam_role_policy" "read_secrets" {
  for_each = local.parameter_names

  name = "read-own-secrets"
  role = aws_iam_role.service[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "ssm:GetParameter"
      Resource = [
        for name in values(each.value) :
        "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter${name}"
      ]
    }]
  })
}

resource "aws_eks_pod_identity_association" "service" {
  for_each = local.parameter_names

  cluster_name    = var.cluster_name
  namespace       = kubernetes_namespace.carepath.metadata[0].name
  service_account = kubernetes_service_account.service[each.key].metadata[0].name
  role_arn        = aws_iam_role.service[each.key].arn
}

# A new association takes some seconds to reach the whole cluster, and a pod is given its role only when it's made.
# One made too early never gets it, so the deployments wait. If that still happens, restart the service (docs/deploy.md)
resource "time_sleep" "pod_identity" {
  create_duration = "30s"

  # Waits again if an association is made anew
  triggers = {
    for service, association in aws_eks_pod_identity_association.service : service => association.association_id
  }

  depends_on = [aws_iam_role_policy.read_secrets]
}
