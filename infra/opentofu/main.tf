locals {
  common_labels = {
    "app.kubernetes.io/part-of"    = "iratkoho"
    "app.kubernetes.io/managed-by" = "opentofu"
  }
}

# 1. Monitoring namespace létrehozása
resource "kubernetes_namespace_v1" "monitoring" {
  metadata {
    name   = "monitoring"
    labels = merge(local.common_labels, { "purpose" = "observability" })
  }
}

# Opcionális app namespace-ek tiszta klaszteren történő bootstraphez
resource "kubernetes_namespace_v1" "app_envs" {
  for_each = var.create_app_namespaces ? var.environments : {}

  metadata {
    name   = each.value.namespace
    labels = merge(local.common_labels, { "environment" = each.key })
  }
}

# 2. Környezetenkénti ResourceQuota
resource "kubernetes_resource_quota_v1" "env_quota" {
  for_each = var.environments

  metadata {
    name      = "iratkoho-${each.key}-quota"
    namespace = each.value.namespace
    labels    = merge(local.common_labels, { "environment" = each.key })
  }

  spec {
    hard = {
      "requests.cpu"    = each.value.requests_cpu
      "limits.cpu"      = each.value.limits_cpu
      "requests.memory" = each.value.requests_memory
      "limits.memory"   = each.value.limits_memory
      "pods"            = each.value.max_pods
    }
  }

  depends_on = [kubernetes_namespace_v1.app_envs]
}

# 3. Környezetenkénti LimitRange (alapértelmezett konténer erőforrás-korlátok)
resource "kubernetes_limit_range_v1" "env_limits" {
  for_each = var.environments

  metadata {
    name      = "iratkoho-${each.key}-limits"
    namespace = each.value.namespace
    labels    = merge(local.common_labels, { "environment" = each.key })
  }

  spec {
    limit {
      type = "Container"
      default = {
        cpu    = "500m"
        memory = "512Mi"
      }
      default_request = {
        cpu    = "100m"
        memory = "128Mi"
      }
    }
  }

  depends_on = [kubernetes_namespace_v1.app_envs]
}

# 4. NetworkPolicy: PostgreSQL (5432) csak az API és Worker podokból érhető el
resource "kubernetes_network_policy_v1" "postgres_restrict" {
  for_each = var.environments

  metadata {
    name      = "iratkoho-postgres-allow-app-only"
    namespace = each.value.namespace
    labels    = merge(local.common_labels, { "environment" = each.key })
  }

  spec {
    pod_selector {
      match_labels = {
        "app.kubernetes.io/component" = "postgres"
      }
    }

    policy_types = ["Ingress"]

    ingress {
      from {
        pod_selector {
          match_expressions {
            key      = "app.kubernetes.io/component"
            operator = "In"
            values   = ["api", "worker"]
          }
        }
      }
      ports {
        protocol = "TCP"
        port     = "5432"
      }
    }
  }

  depends_on = [kubernetes_namespace_v1.app_envs]
}

# 5. NetworkPolicy: Redis (6379) csak az API és Worker podokból érhető el
resource "kubernetes_network_policy_v1" "redis_restrict" {
  for_each = var.environments

  metadata {
    name      = "iratkoho-redis-allow-app-only"
    namespace = each.value.namespace
    labels    = merge(local.common_labels, { "environment" = each.key })
  }

  spec {
    pod_selector {
      match_labels = {
        "app.kubernetes.io/component" = "redis"
      }
    }

    policy_types = ["Ingress"]

    ingress {
      from {
        pod_selector {
          match_expressions {
            key      = "app.kubernetes.io/component"
            operator = "In"
            values   = ["api", "worker"]
          }
        }
      }
      ports {
        protocol = "TCP"
        port     = "6379"
      }
    }
  }

  depends_on = [kubernetes_namespace_v1.app_envs]
}
