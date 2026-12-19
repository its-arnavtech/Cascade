# =========================================================================
# STATUS: VALIDATED BUT DORMANT (2026-07-16)
#
# This AKS module passed `terraform init/validate/plan` (3 resources, quota
# checked), but `apply` was blocked: the target subscription is a Free
# Trial in read-only state (ReadOnlyDisabledSubscription). Phase 1 runs
# against the local kind module in ../local instead. This module is the
# intended production-shaped target once a paid subscription is available;
# do not modify it as part of local-sandbox work.
# =========================================================================
#
# Cascade Data Sentinel -- Phase 1 (Terraform-provisioned AKS sandbox)
#
# Minimal, cheapest-viable sandbox per the POC plan: one resource group,
# one single-node AKS cluster (Free control-plane tier), and a consumption
# budget on the resource group acting as the Cost Guardrail criterion.
#
# The Phase 0 worker/generator/verifier run UNMODIFIED against this stack:
# Redpanda/ClickHouse/Qdrant are deployed onto the cluster from
# ../k8s/*.yaml and reached through `kubectl port-forward`, so the code's
# hardcoded localhost:9092 / localhost:8123 keep working.

terraform {
  required_version = ">= 1.5"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

resource "azurerm_resource_group" "sandbox" {
  name     = var.resource_group_name
  location = var.location

  tags = {
    project = "cascade-data-sentinel"
    phase   = "phase-1"
    purpose = "poc-sandbox"
  }
}

resource "azurerm_kubernetes_cluster" "sandbox" {
  name                = var.cluster_name
  location            = azurerm_resource_group.sandbox.location
  resource_group_name = azurerm_resource_group.sandbox.name
  dns_prefix          = "cascade-sentinel"
  sku_tier            = "Free"

  default_node_pool {
    name            = "default"
    node_count      = 1
    vm_size         = var.node_vm_size
    os_disk_size_gb = 32
  }

  identity {
    type = "SystemAssigned"
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
  }

  tags = azurerm_resource_group.sandbox.tags
}

# Cost Guardrail (POC Section 8): a hard budget on the sandbox resource
# group with email alerts at 50/80/100% of actual spend.
resource "azurerm_consumption_budget_resource_group" "guardrail" {
  name              = "budget-cascade-sentinel-phase1"
  resource_group_id = azurerm_resource_group.sandbox.id

  amount     = var.budget_amount_usd
  time_grain = "Monthly"

  time_period {
    start_date = var.budget_start_date
  }

  dynamic "notification" {
    for_each = [50, 80, 100]
    content {
      enabled        = true
      threshold      = notification.value
      operator       = "GreaterThanOrEqualTo"
      threshold_type = "Actual"
      contact_emails = [var.alert_email]
    }
  }
}
