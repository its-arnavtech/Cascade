variable "cluster_name" {
  description = "kind cluster name; kubectl context becomes kind-<name>. Mirrors the Azure module's aks-cascade-sentinel naming."
  type        = string
  default     = "cascade-sentinel"
}

variable "worker_node_count" {
  description = "Additional 'worker' role nodes beyond the single control-plane node. 0 (default) preserves Phase 1's single-node shape -- verify_phase1.py's Resource Governance check assumes this default and will fail if it's nonzero. Set to 1 only for the Node Failure chaos scenario (Phase 2 Slice 5), which needs something to `docker stop` while the control plane (and the stateful services pinned to it) survives."
  type        = number
  default     = 0
}
