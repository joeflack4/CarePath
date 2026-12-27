# Ingestion module: the data hub on AWS (docs/design-data-hub.md). Kafka with a disk; the four parts of Airflow, which run the steps
# and dbt; the hub's API; and Postgres on RDS, with one database for the hub and one for Airflow. Nothing of it is public: the hub
# is called by the app's database API inside the cluster, or through kubectl (make aws-tunnel).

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
  kafka_address = "kafka.${var.namespace}.svc.cluster.local:9092"
  hub_url       = "http://hub.${var.namespace}.svc.cluster.local:8010"
  airflow_url   = "http://airflow-api-server.${var.namespace}.svc.cluster.local:8080"

  # Amazon's public root certificates, the same files as for Temporal's database (modules/agents)
  ca_source = "${path.module}/../agents/${var.aws_region}-bundle.pem"
  ca_dir    = "/etc/hub/rds-ca"
  ca_file   = "${local.ca_dir}/rds-ca.pem"

  # Every client of the database checks its certificate and name. libpq and asyncpg both read these; the hub's own code takes
  # the file from the address too (service_hub/db.py)
  tls_env = { PGSSLMODE = "verify-full", PGSSLROOTCERT = local.ca_file }

  database_env = merge(local.tls_env, {
    PGHOST     = aws_db_instance.hub.address
    PGPORT     = "5432"
    PGUSER     = "carepath"
    PGDATABASE = "postgres"
  })

  # A password comes from its file into the address when the process starts, so no manifest holds it. The other secrets the image
  # reads from their files itself (service_hub/airflow/start.py)
  hub_database     = "export HUB_DATABASE_URL=\"postgresql://hub:$(cat \"$SECRETS_DIR/HUB_DB_PASSWORD\")@${aws_db_instance.hub.address}:5432/hub?sslmode=verify-full&sslrootcert=${local.ca_file}\""
  airflow_database = "postgresql://airflow:$(cat \"$SECRETS_DIR/AIRFLOW_DB_PASSWORD\")@${aws_db_instance.hub.address}:5432/airflow"
  airflow_exports  = "export HUB_AIRFLOW_DATABASE_URL=\"${local.airflow_database}\" && ${local.hub_database}"
  airflow_start    = "exec /usr/bin/dumb-init -- python /opt/app/service_hub/airflow/start.py" # The image's entry point
  # Light on purpose: "airflow jobs check" loads all of Airflow each time, which took over 30 s of a small CPU share and got pods
  # restarted (2026-12-27). The api-server knows every part's heartbeat. If it can't be asked, that's no reason to restart this part
  airflow_check = <<-PYTHON
    import json, sys, urllib.request
    try:
        parts = json.load(urllib.request.urlopen("${local.airflow_url}/api/v2/monitor/health", timeout=8))
    except Exception:
        sys.exit(0)
    sys.exit(parts[sys.argv[1]]["status"] == "unhealthy")
  PYTHON

  # Kafka keeps what was queued on its disk, so nothing has to be queued again after a restart
  hub_env = merge({ HUB_MLLP_PORT = "0", HUB_KAFKA_KEEPS = "true" }, var.hub_env, local.tls_env, {
    HUB_KAFKA       = local.kafka_address
    HUB_AIRFLOW_URL = local.airflow_url
  })

  airflow_env = merge(local.tls_env, {
    HUB_KAFKA                               = local.kafka_address
    HUB_AIRFLOW_URL                         = local.airflow_url
    HUB_KAFKA_KEEPS                         = local.hub_env.HUB_KAFKA_KEEPS
    AIRFLOW__CORE__EXECUTION_API_SERVER_URL = "${local.airflow_url}/execution/"
    # No Fernet key, as the image has it: Airflow's database holds no secrets of the hub's
  })

  # Each part of Airflow, and, for one without a port, its name in the api-server's health
  airflow_parts = {
    airflow-api-server = { part = "api-server", job = "", cpu = "100m", memory = "768Mi", cpu_limit = "1", memory_limit = "1536Mi" }
    airflow-scheduler  = { part = "scheduler", job = "scheduler", cpu = "250m", memory = "1024Mi", cpu_limit = "1500m", memory_limit = "2Gi" }
    airflow-dag-processor = {
      part = "dag-processor", job = "dag_processor", cpu = "100m", memory = "384Mi", cpu_limit = "500m", memory_limit = "1Gi"
    }
    airflow-triggerer = { part = "triggerer", job = "triggerer", cpu = "50m", memory = "384Mi", cpu_limit = "500m", memory_limit = "1Gi" }
  }

  airflow_workloads = { for name, airflow in local.airflow_parts : name => {
    part          = "ingestion", image = var.airflow_image, uid = 50000, recreate = true
    command       = ["/bin/sh", "-c", "${local.airflow_exports} && ${local.airflow_start} ${airflow.part}"]
    env           = local.airflow_env
    secrets       = var.secrets["airflow"]
    config_maps   = { ingestion-rds-ca = local.ca_dir }
    port          = airflow.job == "" ? 8080 : null
    health_path   = airflow.job == "" ? "/api/v2/monitor/health" : null
    probe_command = airflow.job == "" ? null : ["python", "-c", local.airflow_check, airflow.job]
    cpu           = airflow.cpu, memory = airflow.memory, cpu_limit = airflow.cpu_limit, memory_limit = airflow.memory_limit
  } }

  # Memory asked for: kafka 1024, hub 256 and Airflow 2560, 3840Mi in all (envs/demo/main.tf checks the nodes)
  workloads = merge(local.airflow_workloads, {
    kafka = {
      part = "ingestion", image = "apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f"
      uid  = 1000, port = 9092, recreate = true
      env = {
        KAFKA_NODE_ID                                  = "1"
        KAFKA_PROCESS_ROLES                            = "broker,controller"
        KAFKA_LISTENERS                                = "PLAINTEXT://:9092,CONTROLLER://localhost:9093"
        KAFKA_ADVERTISED_LISTENERS                     = "PLAINTEXT://${local.kafka_address}"
        KAFKA_LISTENER_SECURITY_PROTOCOL_MAP           = "PLAINTEXT:PLAINTEXT,CONTROLLER:PLAINTEXT"
        KAFKA_CONTROLLER_LISTENER_NAMES                = "CONTROLLER"
        KAFKA_CONTROLLER_QUORUM_VOTERS                 = "1@localhost:9093"
        KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR         = "1"
        KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR = "1"
        KAFKA_TRANSACTION_STATE_LOG_MIN_ISR            = "1"
        KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS         = "0"
        KAFKA_NUM_PARTITIONS                           = "3"
        KAFKA_LOG_RETENTION_HOURS                      = "168"
        KAFKA_LOG_RETENTION_BYTES                      = "268435456" # For each of the 9 partitions, so that the 5 GiB disk can't fill up
        KAFKA_LOG_SEGMENT_BYTES                        = "33554432"
        KAFKA_LOG_DIRS                                 = "/var/lib/kafka/data/log" # Not the disk's root, which has lost+found
        KAFKA_HEAP_OPTS                                = "-Xms256m -Xmx512m"
      }
      claim = { name = "kafka-data", path = "/var/lib/kafka/data" }
      cpu   = "200m", memory = "1024Mi", cpu_limit = "1", memory_limit = "1536Mi"
    }
    hub = {
      part = "ingestion", image = var.hub_image, uid = 10001, port = 8010, health_path = "/api/health"
      # The image's own command, after the database's address is made
      command     = ["/bin/sh", "-c", "${local.hub_database} && exec uvicorn service_hub.main:app --host 0.0.0.0 --port 8010 --no-server-header"]
      env         = local.hub_env
      secrets     = var.secrets["hub"]
      config_maps = { ingestion-rds-ca = local.ca_dir }
    }
    # No pod: only the role and service account that the job below runs with. It alone reads the master password
    ingestion-db-init = {
      part    = "ingestion", image = "postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57", uid = 999
      secrets = var.secrets["ingestion-db-init"], identity_only = true
    }
  })

  # Who may connect to whom. Everything else that comes in to a pod of this part is refused
  airflow_apps = keys(local.airflow_parts)
  policies = {
    hub                = { to = ["hub"], from = ["db-api"], ports = ["8010"] }
    kafka              = { to = ["kafka"], from = concat(["hub"], local.airflow_apps), ports = ["9092"] }
    airflow            = { to = local.airflow_apps, from = local.airflow_apps, ports = [] }
    airflow-api-server = { to = ["airflow-api-server"], from = ["hub"], ports = ["8080"] } # The hub asks Airflow how it is
  }

  script = file("${path.module}/create-databases.sh")
  ca_pem = fileexists(local.ca_source) ? file(local.ca_source) : ""
}

data "aws_caller_identity" "current" {}

#================================
# Postgres for the hub and for Airflow
#================================

resource "aws_db_subnet_group" "hub" {
  name       = "${var.name_prefix}-ingestion"
  subnet_ids = var.private_subnet_ids
}

resource "aws_security_group" "database" {
  name        = "${var.name_prefix}-ingestion-database"
  description = "The database of the data hub: only the nodes, where its pods run"
  vpc_id      = var.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "database" {
  security_group_id            = aws_security_group.database.id
  referenced_security_group_id = var.node_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

# The master password, read while Terraform runs and kept nowhere (modules/db_password)
module "password" {
  source    = "../db_password"
  providers = { aws = aws.parameters }

  arn = "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter${var.secrets["ingestion-db-init"]["INGESTION_DB_PASSWORD"]}"
}

# A demo's database: no backups, no final snapshot, so that destroy leaves nothing behind. Its data is lost with it
resource "aws_db_instance" "hub" {
  identifier     = "${var.name_prefix}-hub"
  engine         = "postgres"
  engine_version = "17"
  instance_class = "db.t4g.micro"

  allocated_storage = 20
  storage_type      = "gp3"
  storage_encrypted = true

  username            = "carepath"
  password_wo         = module.password.value
  password_wo_version = var.database_password_version

  db_subnet_group_name   = aws_db_subnet_group.hub.name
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

resource "kubernetes_config_map_v1" "database_ca" {
  metadata {
    name      = "ingestion-rds-ca"
    namespace = var.namespace
  }

  data = { "rds-ca.pem" = local.ca_pem }
}

resource "kubernetes_config_map_v1" "script" {
  metadata {
    name      = "ingestion-db-init"
    namespace = var.namespace
  }

  data = { "create-databases.sh" = local.script }
}

# Kafka's disk. "Delete": it goes when its claim goes, so destroy leaves none behind
resource "kubernetes_storage_class_v1" "kafka" {
  metadata {
    name = "carepath-ingestion-gp3"
  }

  storage_provisioner = "ebs.csi.aws.com"
  reclaim_policy      = "Delete"
  volume_binding_mode = "WaitForFirstConsumer"

  parameters = merge(
    { type = "gp3", encrypted = "true" },
    # So that "make aws-leftovers" knows a disk that was left behind
    { for index, key in sort(keys(var.disk_tags)) : "tagSpecification_${index + 1}" => "${key}=${var.disk_tags[key]}" },
  )
}

# At destroy, the driver gets time to delete the disk before it goes away with the cluster
resource "time_sleep" "disk_cleanup" {
  destroy_duration = "60s"

  depends_on = [kubernetes_storage_class_v1.kafka]
}

resource "kubernetes_persistent_volume_claim_v1" "kafka" {
  wait_until_bound = false # It's bound when the pod starts

  metadata {
    name      = "kafka-data"
    namespace = var.namespace
  }

  spec {
    access_modes       = ["ReadWriteOnce"]
    storage_class_name = kubernetes_storage_class_v1.kafka.metadata[0].name

    resources {
      requests = { storage = "5Gi" }
    }
  }

  depends_on = [time_sleep.disk_cleanup]
}

module "workloads" {
  source = "../workloads"

  namespace    = var.namespace
  cluster_name = var.cluster_name
  aws_region   = var.aws_region
  workloads    = local.workloads

  depends_on = [kubernetes_config_map_v1.database_ca, kubernetes_persistent_volume_claim_v1.kafka]
}

# The users and databases. Airflow's tables come after them, and the pods of the hub and Airflow restart until both are done
resource "kubernetes_job_v1" "databases" {
  metadata {
    name      = "ingestion-db-init-${substr(sha256("${local.script}${local.ca_pem}"), 0, 8)}"
    namespace = var.namespace
  }

  spec {
    backoff_limit = 6

    template {
      metadata {
        labels = { app = "ingestion-db-init", part = "ingestion" }
      }

      spec {
        restart_policy                  = "OnFailure"
        service_account_name            = module.workloads.service_accounts["ingestion-db-init"]
        automount_service_account_token = false
        enable_service_links            = false

        security_context {
          run_as_non_root = true
          run_as_user     = 999
          run_as_group    = 999
          fs_group        = 999
          seccomp_profile {
            type = "RuntimeDefault"
          }
        }

        init_container {
          name    = "read-secrets"
          image   = module.workloads.secrets_init_image
          command = ["/bin/sh", "-c", file("${path.module}/../workloads/fetch_secrets.sh")]

          dynamic "env" {
            for_each = module.workloads.secrets_init_env["ingestion-db-init"]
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
          name    = "create-databases"
          image   = local.workloads["ingestion-db-init"].image
          command = ["/bin/sh", "/scripts/create-databases.sh"]

          dynamic "env" {
            for_each = merge(local.database_env, { SECRETS_DIR = module.workloads.secrets_dir, HOME = "/tmp" })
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
            name = kubernetes_config_map_v1.script.metadata[0].name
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

# Makes Airflow's tables, or brings them up to date. Safe to run again. It runs again with a new image
resource "kubernetes_job_v1" "migrate" {
  metadata {
    name      = "airflow-migrate-${substr(sha256(var.airflow_image), 0, 8)}"
    namespace = var.namespace
  }

  spec {
    backoff_limit = 6

    template {
      metadata {
        labels = { app = "airflow-migrate", part = "ingestion" }
      }

      spec {
        restart_policy                  = "OnFailure"
        service_account_name            = module.workloads.service_accounts["airflow-scheduler"]
        automount_service_account_token = false
        enable_service_links            = false

        security_context {
          run_as_non_root = true
          run_as_user     = 50000
          run_as_group    = 50000
          fs_group        = 50000
          seccomp_profile {
            type = "RuntimeDefault"
          }
        }

        init_container {
          name    = "read-secrets"
          image   = module.workloads.secrets_init_image
          command = ["/bin/sh", "-c", file("${path.module}/../workloads/fetch_secrets.sh")]

          dynamic "env" {
            for_each = module.workloads.secrets_init_env["airflow-scheduler"]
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
          name    = "migrate"
          image   = var.airflow_image
          command = ["/bin/sh", "-c", "${local.airflow_exports} && ${local.airflow_start} init"]

          dynamic "env" {
            for_each = merge(local.airflow_env, { SECRETS_DIR = module.workloads.secrets_dir })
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
            name       = "rds-ca"
            mount_path = local.ca_dir
            read_only  = true
          }

          resources {
            requests = { cpu = "100m", memory = "384Mi" }
            limits   = { cpu = "1", memory = "1Gi" }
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

  depends_on = [kubernetes_job_v1.databases]
}

# Inside the cluster only
resource "kubernetes_service_v1" "hub" {
  for_each = { hub = 8010, kafka = 9092, airflow-api-server = 8080 }

  metadata {
    name      = each.key
    namespace = var.namespace
  }

  spec {
    type     = "ClusterIP"
    selector = { app = each.key }

    port {
      port        = each.value
      target_port = each.value
    }
  }
}

#================================
# Who may connect to what
#================================

resource "kubernetes_network_policy_v1" "deny" {
  metadata {
    name      = "ingestion-deny-ingress"
    namespace = var.namespace
  }

  spec {
    pod_selector {
      match_labels = { part = "ingestion" }
    }
    policy_types = ["Ingress"]
  }
}

resource "kubernetes_network_policy_v1" "allow" {
  for_each = local.policies

  metadata {
    name      = "ingestion-${each.key}"
    namespace = var.namespace
  }

  spec {
    pod_selector {
      match_expressions {
        key      = "app"
        operator = "In"
        values   = each.value.to
      }
    }
    policy_types = ["Ingress"]

    ingress {
      dynamic "from" {
        for_each = each.value.from
        content {
          pod_selector {
            match_labels = { app = from.value }
          }
        }
      }
      dynamic "ports" {
        for_each = each.value.ports
        content {
          port     = ports.value
          protocol = "TCP"
        }
      }
    }
  }
}
