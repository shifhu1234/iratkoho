variable "kubeconfig_path" {
  description = "A helyi kubeconfig fájl elérési útja"
  type        = string
  default     = "~/.kube/config"
}

variable "kube_context" {
  description = "A használandó Kubernetes kontextus neve"
  type        = string
  default     = "kind-iratkoho"
}

variable "create_app_namespaces" {
  description = "Létrehozza-e az OpenTofu az iratkoho-dev és iratkoho-prod namespace-eket (friss klaszteren true, már ArgoCD/Helm által létrehozott klaszteren false)"
  type        = bool
  default     = false
}

variable "environments" {
  description = "Környezetenkénti ResourceQuota paraméterek"
  type = map(object({
    namespace       = string
    requests_cpu    = string
    limits_cpu      = string
    requests_memory = string
    limits_memory   = string
    max_pods        = string
  }))
  default = {
    dev = {
      namespace       = "iratkoho-dev"
      requests_cpu    = "2"
      limits_cpu      = "4"
      requests_memory = "2Gi"
      limits_memory   = "4Gi"
      max_pods        = "20"
    }
    prod = {
      namespace       = "iratkoho-prod"
      requests_cpu    = "4"
      limits_cpu      = "8"
      requests_memory = "4Gi"
      limits_memory   = "8Gi"
      max_pods        = "40"
    }
  }
}
