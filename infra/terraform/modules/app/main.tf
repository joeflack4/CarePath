# App Module: the pages' APIs on EKS. The database API, the chat API, and MongoDB unless it's an outside one.
# The page itself is on S3 (modules/front_door), at the same address as the APIs.

locals {
  in_cluster_mongo = var.mongodb == "in_cluster"

  # The hub's caps on minutes are for Cloud Run, where it's paid for by the minute. In the cluster it's always on
  hub_env = var.hub_url == "" ? {} : { HUB_URL = var.hub_url, HUB_MINUTES_PER_DAY = "0", HUB_MINUTES_PER_VISITOR = "0" }
  db_api_env = merge(var.app_env, local.hub_env, {
    DATA_STORE            = "mongo"
    MONGODB_DB_NAME       = "carepath"
    PAGE_IS_ELSEWHERE     = "false" # The page and the APIs share an address, so the session cookie reaches them
    TRUST_X_FORWARDED_FOR = "true"  # CloudFront adds the caller's address last (modules/front_door)
    CORS_ORIGINS          = ""
    API_PORT_DB_API       = "8001"
    LOG_LEVEL             = var.log_level
    AGENT_SERVICE_URL     = var.agent_service_url
    MONGODB_SEED_IF_EMPTY = tostring(local.in_cluster_mongo)
    MONGODB_CHAT_LOG_DAYS = "7"
    MONGODB_REFRESH_DAYS  = local.in_cluster_mongo ? "1" : "0"
  })

  chat_api_env = merge(var.app_env, {
    DB_API_BASE_URL       = "http://db-api-service.${var.namespace}.svc.cluster.local:8001"
    TRUST_X_FORWARDED_FOR = "true"
    CORS_ORIGINS          = ""
    CHAT_API_PORT         = "8002"
    LOG_LEVEL             = var.log_level
  })

  workloads = { for name, workload in {
    "db-api" = {
      part = "app", image = var.db_api_image, uid = 10001, port = 8001, health_path = "/health"
      env  = local.db_api_env, secrets = lookup(var.secrets, "db-api", {})
    }
    "chat-api" = {
      part = "app", image = var.chat_api_image, uid = 10001, port = 8002, health_path = "/health", ready_path = "/ready"
      env  = local.chat_api_env, secrets = lookup(var.secrets, "chat-api", {})
    }
    "mongo" = {
      part         = "app", image = "mongo:7@sha256:2e7d41a1f44c2298ee549ab9be485f1e09fc80864b39d55b2a738d7bd8651208", uid = 999, port = 27017, recreate = true
      env          = { MONGO_INITDB_ROOT_USERNAME = "carepath", MONGO_INITDB_ROOT_PASSWORD_FILE = "/run/secrets/carepath/MONGODB_PASSWORD" }
      secrets      = lookup(var.secrets, "mongo", {})
      claim        = { name = "mongo-data", path = "/data/db" }
      cpu_limit    = "1"
      memory_limit = "1Gi"
    }
  } : name => workload if name != "mongo" || local.in_cluster_mongo }

  # What the front door reaches, on fixed ports of the nodes
  public = { "db-api" = { port = 8001, node_port = 30001 }, "chat-api" = { port = 8002, node_port = 30002 } }
}

module "workloads" {
  source = "../workloads"

  namespace    = var.namespace
  cluster_name = var.cluster_name
  aws_region   = var.aws_region
  workloads    = local.workloads

  depends_on = [kubernetes_persistent_volume_claim_v1.mongo]
}

# Never "LoadBalancer": Kubernetes would make one that Terraform doesn't know of
resource "kubernetes_service_v1" "public" {
  for_each = local.public

  metadata {
    name      = "${each.key}-service"
    namespace = var.namespace
  }

  spec {
    type     = "NodePort"
    selector = { app = each.key }

    port {
      port        = each.value.port
      target_port = each.value.port
      node_port   = each.value.node_port
    }
  }
}

resource "kubernetes_horizontal_pod_autoscaler_v2" "public" {
  for_each = local.public

  metadata {
    name      = each.key
    namespace = var.namespace
  }

  spec {
    min_replicas = 1
    max_replicas = var.max_replicas

    scale_target_ref {
      api_version = "apps/v1"
      kind        = "Deployment"
      name        = each.key
    }

    metric {
      type = "Resource"
      resource {
        name = "cpu"
        target {
          type                = "Utilization"
          average_utilization = 60
        }
      }
    }
  }

  depends_on = [module.workloads]
}

#================================
# MongoDB in the cluster
#================================

# "Delete": the disk goes when its claim goes, so destroy leaves none behind
resource "kubernetes_storage_class_v1" "gp3" {
  count = local.in_cluster_mongo ? 1 : 0

  metadata {
    name = "carepath-gp3"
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
  count = local.in_cluster_mongo ? 1 : 0

  destroy_duration = "60s"

  depends_on = [kubernetes_storage_class_v1.gp3]
}

resource "kubernetes_persistent_volume_claim_v1" "mongo" {
  count = local.in_cluster_mongo ? 1 : 0

  wait_until_bound = false # It's bound when the pod starts

  metadata {
    name      = "mongo-data"
    namespace = var.namespace
  }

  spec {
    access_modes       = ["ReadWriteOnce"]
    storage_class_name = kubernetes_storage_class_v1.gp3[0].metadata[0].name

    resources {
      requests = { storage = "5Gi" }
    }
  }

  depends_on = [time_sleep.disk_cleanup]
}

resource "kubernetes_service_v1" "mongo" {
  count = local.in_cluster_mongo ? 1 : 0

  metadata {
    name      = "mongo"
    namespace = var.namespace
  }

  spec {
    type     = "ClusterIP"
    selector = { app = "mongo" }

    port {
      port        = 27017
      target_port = 27017
    }
  }
}

# Only the database API may connect to it
resource "kubernetes_network_policy_v1" "mongo" {
  count = local.in_cluster_mongo ? 1 : 0

  metadata {
    name      = "mongo"
    namespace = var.namespace
  }

  spec {
    pod_selector {
      match_labels = { app = "mongo" }
    }
    policy_types = ["Ingress"]

    ingress {
      from {
        pod_selector {
          match_labels = { app = "db-api" }
        }
      }
      ports {
        port     = "27017"
        protocol = "TCP"
      }
    }
  }
}
