# Cascade Data Sentinel -- Phase 1 (LOCAL Terraform-provisioned sandbox)
#
# Zero-cost stand-in for the dormant AKS module in ../azure: a single-node
# kind cluster provisioned through Terraform so the Phase 1 criteria
# (Apply Parity, Resource Governance) exercise the same IaC workflow.
# Naming mirrors the Azure module ("cascade-sentinel" sandbox); kind has
# no taggable resources, so the Azure module's tags live here as labels
# on the node.

terraform {
  required_version = ">= 1.5"

  required_providers {
    kind = {
      source  = "tehcyx/kind"
      version = "~> 0.5"
    }
    time = {
      source  = "hashicorp/time"
      version = "~> 0.12"
    }
  }
}

provider "kind" {}

resource "kind_cluster" "sandbox" {
  name           = var.cluster_name
  wait_for_ready = true

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"

    node {
      role = "control-plane"

      labels = {
        project = "cascade-data-sentinel"
        phase   = "phase-1"
        purpose = "poc-sandbox"
      }
    }

    # Opt-in second node (see variables.tf) for the Node Failure chaos
    # scenario -- stateful services (redpanda/clickhouse/qdrant) are
    # pinned to the control-plane node via nodeSelector so their data
    # survives when this node is docker-stopped mid-test; the stateless
    # consumers scheduled here are what actually get evicted and
    # rescheduled.
    dynamic "node" {
      for_each = range(var.worker_node_count)
      content {
        role = "worker"

        labels = {
          project = "cascade-data-sentinel"
          phase   = "phase-2-slice-5"
          purpose = "chaos-node-failure-target"
        }
      }
    }
  }
}

# Captured once at apply time; verify_phase1.py compares this against the
# clock to prove the sandbox lifetime stays bounded (Resource Governance).
resource "time_static" "provisioned" {
  depends_on = [kind_cluster.sandbox]
}
