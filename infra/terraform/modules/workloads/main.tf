# Workloads: every pod of this deployment is made here, so that each is hardened the same way and gets its secrets the same way.
#
# Each workload has a Kubernetes service account. One that needs AWS is tied by EKS Pod Identity to a role of its own, which
# can read its own parameters in SSM Parameter Store and do nothing else (unless `policy` says so). A person puts the values
# there (scripts/aws_secrets.py); Terraform knows only their names, so no value is ever in its state. Don't add an
# aws_ssm_parameter resource or data source: either would copy the value into it. An init container reads the values into
# files that only this pod has, in memory.

locals {
  secrets_dir = "/run/secrets/carepath"

  roles = { for name, workload in var.workloads : name => workload if length(workload.secrets) > 0 || workload.policy != null }

  with_secrets = { for name, workload in var.workloads : name => workload if length(workload.secrets) > 0 }

  secrets_init_env = {
    for name, workload in var.workloads : name => {
      SECRETS_DIR    = local.secrets_dir
      SSM_PARAMETERS = join(" ", [for setting, parameter in workload.secrets : "${setting}=${parameter}"])
      AWS_REGION     = var.aws_region
      HOME           = "/tmp" # The CLI wants one it can write to
    }
  }
}

data "aws_caller_identity" "current" {}

resource "kubernetes_service_account_v1" "workload" {
  for_each = var.workloads

  metadata {
    name      = each.key
    namespace = var.namespace
  }

  # None of them calls the Kubernetes API. Pod Identity brings its own token
  automount_service_account_token = false
}

resource "aws_iam_role" "workload" {
  for_each = local.roles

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
  for_each = local.with_secrets

  name = "read-own-secrets"
  role = aws_iam_role.workload[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "ssm:GetParameter"
      Resource = [
        for parameter in values(each.value.secrets) :
        "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter${parameter}"
      ]
    }]
  })
}

resource "aws_iam_role_policy" "extra" {
  for_each = { for name, workload in var.workloads : name => workload if workload.policy != null }

  name   = "${each.key}-access"
  role   = aws_iam_role.workload[each.key].id
  policy = each.value.policy
}

resource "aws_eks_pod_identity_association" "workload" {
  for_each = local.roles

  cluster_name    = var.cluster_name
  namespace       = var.namespace
  service_account = kubernetes_service_account_v1.workload[each.key].metadata[0].name
  role_arn        = aws_iam_role.workload[each.key].arn
}

# A new association takes some seconds to reach the whole cluster, and a pod is given its role only when it's made.
# One made too early never gets it, so the deployments wait. If that still happens, restart the service (docs/deploy.md)
resource "time_sleep" "pod_identity" {
  create_duration = "30s"

  # Waits again if an association is made anew
  triggers = {
    for name, association in aws_eks_pod_identity_association.workload : name => association.association_id
  }

  depends_on = [aws_iam_role_policy.read_secrets, aws_iam_role_policy.extra]
}

resource "kubernetes_deployment_v1" "workload" {
  for_each = { for name, workload in var.workloads : name => workload if !workload.identity_only }

  metadata {
    name      = each.key
    namespace = var.namespace
    labels    = { app = each.key, part = each.value.part }
  }

  spec {
    replicas = each.value.replicas

    selector {
      match_labels = { app = each.key }
    }

    strategy {
      type = each.value.recreate ? "Recreate" : "RollingUpdate"
    }

    template {
      metadata {
        labels = { app = each.key, part = each.value.part }
      }

      spec {
        service_account_name            = kubernetes_service_account_v1.workload[each.key].metadata[0].name
        automount_service_account_token = false
        enable_service_links            = false # Else a Service named "temporal" sets TEMPORAL_PORT and the like

        security_context {
          run_as_non_root = true
          run_as_user     = each.value.uid
          run_as_group    = each.value.uid
          fs_group        = each.value.uid
          seccomp_profile {
            type = "RuntimeDefault"
          }
        }

        # Reads this workload's secrets into files, before it starts
        dynamic "init_container" {
          for_each = length(each.value.secrets) > 0 ? [1] : []
          content {
            name    = "read-secrets"
            image   = var.secrets_init_image
            command = ["/bin/sh", "-c", file("${path.module}/fetch_secrets.sh")]

            dynamic "env" {
              for_each = local.secrets_init_env[each.key]
              content {
                name  = env.key
                value = env.value
              }
            }

            volume_mount {
              name       = "secrets"
              mount_path = local.secrets_dir
            }

            resources {
              requests = { cpu = "50m", memory = "128Mi" }
              limits   = { cpu = "500m", memory = "256Mi" }
            }

            security_context {
              allow_privilege_escalation = false
              capabilities {
                drop = ["ALL"]
              }
            }
          }
        }

        container {
          name    = each.key
          image   = each.value.image
          command = each.value.command

          dynamic "port" {
            for_each = each.value.port == null ? [] : [each.value.port]
            content {
              container_port = port.value
            }
          }

          dynamic "env" {
            for_each = merge(each.value.env, length(each.value.secrets) > 0 ? { SECRETS_DIR = local.secrets_dir } : {})
            content {
              name  = env.key
              value = env.value
            }
          }

          dynamic "volume_mount" {
            for_each = length(each.value.secrets) > 0 ? [1] : []
            content {
              name       = "secrets"
              mount_path = local.secrets_dir
              read_only  = true
            }
          }

          dynamic "volume_mount" {
            for_each = each.value.config_maps
            content {
              name       = volume_mount.key
              mount_path = volume_mount.value
              read_only  = true
            }
          }

          dynamic "volume_mount" {
            for_each = each.value.claim == null ? [] : [each.value.claim]
            content {
              name       = "data"
              mount_path = volume_mount.value.path
            }
          }

          resources {
            requests = { cpu = each.value.cpu, memory = each.value.memory }
            limits   = { cpu = each.value.cpu_limit, memory = each.value.memory_limit }
          }

          security_context {
            allow_privilege_escalation = false
            capabilities {
              drop = ["ALL"]
            }
          }

          # Health: asked over HTTP if there's a path, by a command if there's one, else whether the port takes a connection
          liveness_probe {
            dynamic "http_get" {
              for_each = each.value.health_path == null ? [] : [each.value.health_path]
              content {
                path = http_get.value
                port = coalesce(each.value.health_port, each.value.port)
              }
            }
            dynamic "tcp_socket" {
              for_each = each.value.health_path == null && each.value.probe_command == null ? [1] : []
              content {
                port = coalesce(each.value.health_port, each.value.port)
              }
            }
            dynamic "exec" {
              for_each = each.value.probe_command == null ? [] : [each.value.probe_command]
              content {
                command = exec.value
              }
            }
            initial_delay_seconds = 60
            period_seconds        = each.value.probe_command == null ? 20 : 60 # A command may take a while, and much CPU
            timeout_seconds       = each.value.probe_command == null ? 10 : 30
            failure_threshold     = 6
          }

          readiness_probe {
            dynamic "http_get" {
              for_each = each.value.health_path == null ? [] : [each.value.health_path]
              content {
                path = coalesce(each.value.ready_path, http_get.value)
                port = coalesce(each.value.health_port, each.value.port)
              }
            }
            dynamic "tcp_socket" {
              for_each = each.value.health_path == null && each.value.probe_command == null ? [1] : []
              content {
                port = coalesce(each.value.health_port, each.value.port)
              }
            }
            dynamic "exec" {
              for_each = each.value.probe_command == null ? [] : [each.value.probe_command]
              content {
                command = exec.value
              }
            }
            initial_delay_seconds = 5
            period_seconds        = each.value.probe_command == null ? 10 : 30
            timeout_seconds       = each.value.probe_command == null ? 10 : 30
            failure_threshold     = 3
          }
        }

        dynamic "volume" {
          for_each = length(each.value.secrets) > 0 ? [1] : []
          content {
            name = "secrets"
            empty_dir {
              medium     = "Memory"
              size_limit = "1Mi"
            }
          }
        }

        dynamic "volume" {
          for_each = each.value.config_maps
          content {
            name = volume.key
            config_map {
              name = volume.key
            }
          }
        }

        dynamic "volume" {
          for_each = each.value.claim == null ? [] : [each.value.claim]
          content {
            name = "data"
            persistent_volume_claim {
              claim_name = volume.value.name
            }
          }
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition     = length(setintersection(keys(each.value.env), keys(each.value.secrets))) == 0
      error_message = "A secret of ${each.key} is also in its manifest's environment."
    }
  }

  depends_on = [time_sleep.pod_identity, aws_iam_role_policy.read_secrets]
}
