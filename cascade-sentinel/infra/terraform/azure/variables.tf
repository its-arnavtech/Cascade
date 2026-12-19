variable "subscription_id" {
  description = "Azure subscription to deploy the sandbox into."
  type        = string
}

variable "location" {
  description = "Azure region for the sandbox."
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource group holding every Phase 1 resource (single blast radius for teardown and budget)."
  type        = string
  default     = "rg-cascade-sentinel-phase1"
}

variable "cluster_name" {
  description = "AKS cluster name."
  type        = string
  default     = "aks-cascade-sentinel"
}

variable "node_vm_size" {
  description = "Node pool VM size. B2ms (2 vCPU / 8 GiB, burstable) is the cheapest size that comfortably fits Redpanda + ClickHouse + Qdrant."
  type        = string
  default     = "Standard_B2ms"
}

variable "budget_amount_usd" {
  description = "Monthly budget cap (USD) for the Cost Guardrail criterion."
  type        = number
  default     = 25
}

variable "budget_start_date" {
  description = "Budget period start. Azure requires the first day of the current or a future month, RFC3339."
  type        = string
  default     = "2026-07-01T00:00:00Z"
}

variable "alert_email" {
  description = "Email that receives budget threshold alerts."
  type        = string
}
