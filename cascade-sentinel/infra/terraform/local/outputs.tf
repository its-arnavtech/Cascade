output "cluster_name" {
  value = kind_cluster.sandbox.name
}

output "kubectl_context" {
  value = "kind-${kind_cluster.sandbox.name}"
}

output "provisioned_at" {
  description = "Apply timestamp used by the Resource Governance lifetime check."
  value       = time_static.provisioned.rfc3339
}
