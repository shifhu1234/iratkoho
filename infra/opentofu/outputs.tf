output "monitoring_namespace" {
  description = "A létrehozott monitoring namespace neve"
  value       = kubernetes_namespace_v1.monitoring.metadata[0].name
}

output "managed_quotas" {
  description = "Környezetenként létrehozott ResourceQuota nevek"
  value       = { for k, v in kubernetes_resource_quota_v1.env_quota : k => v.metadata[0].name }
}

output "managed_network_policies" {
  description = "Adatbázis és Redis védelmére létrehozott NetworkPolicy erőforrások"
  value = {
    postgres = { for k, v in kubernetes_network_policy_v1.postgres_restrict : k => v.metadata[0].name }
    redis    = { for k, v in kubernetes_network_policy_v1.redis_restrict : k => v.metadata[0].name }
  }
}
