# Agents module: the clinic service agent on AWS (docs/design-agent-on-aws.md). A Temporal server, which keeps every step
# of every case in Postgres; the service that the app talks to (agents-api); and the worker that does the work, which alone
# may call the model in Amazon Bedrock.

terraform {
  required_providers {
    kubernetes = {
      source = "hashicorp/kubernetes"
    }
    aws = {
      source                = "hashicorp/aws"
      configuration_aliases = [aws.parameters] # Only for reading the password
    }
  }
}

locals {
  # As the Makefile's image and service_agents/temporal/setup-schema.sh
  temporal_address = "temporal.${var.namespace}.svc.cluster.local:7233"
  schema_script    = file("${path.module}/../../../../service_agents/temporal/setup-schema.sh")
  password_setting = "POSTGRES_PWD"
  password_name    = var.secrets["temporal"][local.password_setting]

  # Amazon's root certificates for this region's databases, public. The server and the schema tool check the database's
  # certificate and name against them (https://truststore.pki.rds.amazonaws.com)
  ca_source = "${path.module}/${var.aws_region}-bundle.pem"
  ca_dir    = "/etc/temporal/rds-ca"
  ca_file   = "${local.ca_dir}/rds-ca.pem"

  database_env = {
    DB                = "postgres12"
    POSTGRES_SEEDS    = aws_db_instance.temporal.address
    DB_PORT           = "5432"
    POSTGRES_USER     = "temporal"
    DBNAME            = "temporal"
    VISIBILITY_DBNAME = "temporal_visibility"
    SQL_TLS_ENABLED   = "true" # RDS refuses connections without it
    # The same, as temporal-sql-tool in setup-schema.sh reads it. It checks the name unless it's told not to
    SQL_TLS         = "true"
    SQL_TLS_CA_FILE = local.ca_file
  }

  temporal_env = merge(local.database_env, {
    SQL_CA                = local.ca_file
    SQL_HOST_VERIFICATION = "true"
    NUM_HISTORY_SHARDS    = "512" # Set for good when the database is new
    # A db.t4g.micro takes about 100 connections, and each part of the server has its own pool
    SQL_MAX_CONNS          = "10"
    SQL_MAX_IDLE_CONNS     = "10"
    SQL_VIS_MAX_CONNS      = "4"
    SQL_VIS_MAX_IDLE_CONNS = "4"
  })

  service_env = {
    TEMPORAL_ADDRESS     = local.temporal_address
    TEMPORAL_NAMESPACE   = "carepath" # The worker makes it if it's missing
    AGENTS_TOOLS_URL     = var.tools_url
    AGENT_MODEL_PROVIDER = "bedrock"
    BEDROCK_MODEL        = var.bedrock_model
    BEDROCK_REGION       = var.bedrock_region
    AWS_REGION           = var.aws_region
    AGENTS_USD_PER_RUN   = "0.01" # Money: ask Joe before raising these
    AGENTS_RUNS_PER_DAY  = "100"
  }

  workloads = {
    temporal = {
      part = "agents", image = "temporalio/server:1.32.4@sha256:2626fe0b9d50c6db7337f079442c9ac2ea2b141306d16ba4ed1645e73b8e2139", uid = 1000, port = 7233, recreate = true
      # The password comes from its file, so that no manifest holds it
      command     = ["/bin/sh", "-c", "export POSTGRES_PWD=\"$(cat \"$SECRETS_DIR/POSTGRES_PWD\")\" && exec /etc/temporal/entrypoint.sh"]
      env         = local.temporal_env
      secrets     = var.secrets["temporal"]
      config_maps = { temporal-dynamicconfig = "/etc/temporal/config/dynamicconfig", temporal-rds-ca = local.ca_dir }
      cpu         = "200m", memory = "512Mi", cpu_limit = "1", memory_limit = "1Gi"
    }
    temporal-ui = {
      part = "agents", image = "temporalio/ui:2.61.0@sha256:182cf87609221e4629beb63e81642c04933b4527681f2ac0a669188e4cd2901a", uid = 1000, port = 8080
      env  = { TEMPORAL_ADDRESS = local.temporal_address, TEMPORAL_UI_PORT = "8080" }
      cpu  = "20m", memory = "64Mi", cpu_limit = "200m", memory_limit = "256Mi"
    }
    agents-api = {
      part    = "agents", image = var.agents_image, uid = 10001, port = 8003, health_path = "/api/health", ready_path = "/api/ready"
      command = ["uvicorn", "service_agents.api:app", "--host", "0.0.0.0", "--port", "8003", "--no-server-header"]
      env     = local.service_env
      secrets = var.secrets["agents-api"]
    }
    agents-worker = {
      part    = "agents", image = var.agents_image, uid = 10001, health_port = 8004, health_path = "/api/health", ready_path = "/api/ready"
      command = ["python", "-m", "service_agents.worker"]
      env     = local.service_env
      secrets = var.secrets["agents-worker"]
      policy  = local.bedrock_policy
    }
  }

  # AWS's three statements for a global inference profile: the profile, the model in this region, and the model wherever
  # the request is sent. https://docs.aws.amazon.com/bedrock/latest/userguide/global-cross-region-inference.md
  foundation_model = trimprefix(var.bedrock_model, "global.")
  profile_arn      = "arn:aws:bedrock:${var.bedrock_region}:${data.aws_caller_identity.current.account_id}:inference-profile/${var.bedrock_model}"
  bedrock_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = "bedrock:InvokeModel" # What the Converse call needs. Nothing streams
        Resource  = local.profile_arn
        Condition = { StringEquals = { "aws:RequestedRegion" = var.bedrock_region } }
      },
      {
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel"
        Resource = "arn:aws:bedrock:${var.bedrock_region}::foundation-model/${local.foundation_model}"
        Condition = { StringEquals = {
          "aws:RequestedRegion"         = var.bedrock_region
          "bedrock:InferenceProfileArn" = local.profile_arn
        } }
      },
      {
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel"
        Resource = "arn:aws:bedrock:::foundation-model/${local.foundation_model}"
        Condition = { StringEquals = {
          "aws:RequestedRegion"         = "unspecified"
          "bedrock:InferenceProfileArn" = local.profile_arn
        } }
      },
    ]
  })
}

data "aws_caller_identity" "current" {}

#================================
# Postgres for Temporal
#================================

resource "aws_db_subnet_group" "temporal" {
  name       = "${var.name_prefix}-temporal"
  subnet_ids = var.private_subnet_ids
}

resource "aws_security_group" "database" {
  name        = "${var.name_prefix}-database"
  description = "The database of Temporal: only the nodes, where its pods run"
  vpc_id      = var.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "database" {
  security_group_id            = aws_security_group.database.id
  referenced_security_group_id = var.node_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

# The password, read while Terraform runs and kept nowhere (modules/db_password)
module "password" {
  source    = "../db_password"
  providers = { aws = aws.parameters }

  arn = "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter${local.password_name}"
}

# A demo's database: no backups, no final snapshot, so that destroy leaves nothing behind. Its data is lost with it
resource "aws_db_instance" "temporal" {
  identifier     = "${var.name_prefix}-temporal"
  engine         = "postgres"
  engine_version = "17"
  instance_class = "db.t4g.micro"

  allocated_storage = 20
  storage_type      = "gp3"
  storage_encrypted = true

  username            = "temporal"
  password_wo         = module.password.value
  password_wo_version = var.database_password_version

  db_subnet_group_name   = aws_db_subnet_group.temporal.name
  vpc_security_group_ids = [aws_security_group.database.id]
  publicly_accessible    = false
  multi_az               = false

  backup_retention_period  = 0
  delete_automated_backups = true
  skip_final_snapshot      = true
  deletion_protection      = var.deletion_protection
  apply_immediately        = true
}

#================================
# On the cluster
#================================

resource "kubernetes_config_map_v1" "schema" {
  metadata {
    name      = "temporal-schema"
    namespace = var.namespace
  }

  data = { "setup-schema.sh" = local.schema_script }
}

# Temporal's live settings, the file that docker-compose.temporal.yml mounts too. The image wants it
resource "kubernetes_config_map_v1" "dynamicconfig" {
  metadata {
    name      = "temporal-dynamicconfig"
    namespace = var.namespace
  }

  data = { "docker.yaml" = file("${path.module}/../../../../service_agents/temporal/dynamicconfig.yaml") }
}

# A region without its file is refused by envs/demo
resource "kubernetes_config_map_v1" "database_ca" {
  metadata {
    name      = "temporal-rds-ca"
    namespace = var.namespace
  }

  data = { "rds-ca.pem" = fileexists(local.ca_source) ? file(local.ca_source) : "" }
}

module "workloads" {
  source = "../workloads"

  namespace    = var.namespace
  cluster_name = var.cluster_name
  aws_region   = var.aws_region
  workloads    = local.workloads

  depends_on = [kubernetes_config_map_v1.dynamicconfig, kubernetes_config_map_v1.database_ca]
}

# Makes Temporal's databases and tables, or brings them up to date. Safe to run again. The server restarts until it's done.
# It runs again when the script changes
resource "kubernetes_job_v1" "schema" {
  metadata {
    name      = "temporal-schema-${substr(sha256("${local.schema_script}${kubernetes_config_map_v1.database_ca.data["rds-ca.pem"]}"), 0, 8)}"
    namespace = var.namespace
  }

  spec {
    backoff_limit = 6

    template {
      metadata {
        labels = { app = "temporal-schema", part = "agents" }
      }

      spec {
        restart_policy                  = "OnFailure"
        service_account_name            = module.workloads.service_accounts["temporal"]
        automount_service_account_token = false
        enable_service_links            = false

        security_context {
          run_as_non_root = true
          run_as_user     = 1000
          run_as_group    = 1000
          fs_group        = 1000
          seccomp_profile {
            type = "RuntimeDefault"
          }
        }

        init_container {
          name    = "read-secrets"
          image   = module.workloads.secrets_init_image
          command = ["/bin/sh", "-c", file("${path.module}/../workloads/fetch_secrets.sh")]

          dynamic "env" {
            for_each = module.workloads.secrets_init_env["temporal"]
            content {
              name  = env.key
              value = env.value
            }
          }

          volume_mount {
            name       = "secrets"
            mount_path = module.workloads.secrets_dir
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

        container {
          name    = "setup-schema"
          image   = "temporalio/admin-tools:1.32.4@sha256:23566c9013ff7d89f9e6cb30c92361e2f34110ebb52d0236a56b75fe8bd4fc08"
          command = ["/bin/sh", "-c", "export POSTGRES_PWD=\"$(cat \"$SECRETS_DIR/POSTGRES_PWD\")\" && exec sh /scripts/setup-schema.sh"]

          dynamic "env" {
            for_each = merge(local.database_env, { SECRETS_DIR = module.workloads.secrets_dir })
            content {
              name  = env.key
              value = env.value
            }
          }

          volume_mount {
            name       = "secrets"
            mount_path = module.workloads.secrets_dir
            read_only  = true
          }

          volume_mount {
            name       = "scripts"
            mount_path = "/scripts"
            read_only  = true
          }

          volume_mount {
            name       = "rds-ca"
            mount_path = local.ca_dir
            read_only  = true
          }

          resources {
            requests = { cpu = "50m", memory = "64Mi" }
            limits   = { cpu = "500m", memory = "256Mi" }
          }

          security_context {
            allow_privilege_escalation = false
            capabilities {
              drop = ["ALL"]
            }
          }
        }

        volume {
          name = "secrets"
          empty_dir {
            medium     = "Memory"
            size_limit = "1Mi"
          }
        }

        volume {
          name = "scripts"
          config_map {
            name = kubernetes_config_map_v1.schema.metadata[0].name
          }
        }

        volume {
          name = "rds-ca"
          config_map {
            name = kubernetes_config_map_v1.database_ca.metadata[0].name
          }
        }
      }
    }
  }

  wait_for_completion = true

  timeouts {
    create = "10m"
    update = "10m"
  }

  depends_on = [aws_vpc_security_group_ingress_rule.database]
}

resource "kubernetes_service_v1" "temporal" {
  for_each = { temporal = 7233, temporal-ui = 8080 }

  metadata {
    name      = each.key
    namespace = var.namespace
  }

  # Neither has a way in from outside. The UI: kubectl port-forward
  spec {
    type     = "ClusterIP"
    selector = { app = each.key }

    port {
      port        = each.value
      target_port = each.value
    }
  }
}

resource "kubernetes_service_v1" "agents_api" {
  metadata {
    name      = "agents-api"
    namespace = var.namespace
  }

  # A port of the nodes only for the front door's load balancer. Never "LoadBalancer"
  spec {
    type     = var.public ? "NodePort" : "ClusterIP"
    selector = { app = "agents-api" }

    port {
      port        = 8003
      target_port = 8003
      node_port   = var.public ? 30003 : null
    }
  }
}

#================================
# Who may connect to what
#================================

# Nothing gets in to a pod of the agents' part unless a rule below says so
resource "kubernetes_network_policy_v1" "deny" {
  metadata {
    name      = "agents-deny-ingress"
    namespace = var.namespace
  }

  spec {
    pod_selector {
      match_labels = { part = "agents" }
    }
    policy_types = ["Ingress"]
  }
}

# Temporal has no sign-in, so only the agents' own pods may reach it
resource "kubernetes_network_policy_v1" "temporal" {
  metadata {
    name      = "temporal"
    namespace = var.namespace
  }

  spec {
    pod_selector {
      match_labels = { app = "temporal" }
    }
    policy_types = ["Ingress"]

    ingress {
      dynamic "from" {
        for_each = ["agents-api", "agents-worker", "temporal-ui"]
        content {
          pod_selector {
            match_labels = { app = from.value }
          }
        }
      }
      ports {
        port     = "7233"
        protocol = "TCP"
      }
    }

    # The server's parts talk to each other
    ingress {
      from {
        pod_selector {
          match_labels = { app = "temporal" }
        }
      }
    }
  }
}

# agents-api is reached from the database API, and from the load balancer if it's public. A request through a node's port
# comes with the node's address, so then the VPC is allowed. Every request still needs the app's key
resource "kubernetes_network_policy_v1" "agents_api" {
  metadata {
    name      = "agents-api"
    namespace = var.namespace
  }

  spec {
    pod_selector {
      match_labels = { app = "agents-api" }
    }
    policy_types = ["Ingress"]

    ingress {
      dynamic "from" {
        for_each = var.public ? [var.vpc_cidr] : []
        content {
          ip_block {
            cidr = from.value
          }
        }
      }
      from {
        pod_selector {
          match_labels = { app = "db-api" }
        }
      }
      ports {
        port     = "8003"
        protocol = "TCP"
      }
    }
  }
}
