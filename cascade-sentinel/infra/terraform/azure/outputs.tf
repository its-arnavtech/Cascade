output "resource_group_name" {
  value = azurerm_resource_group.sandbox.name
}

output "cluster_name" {
  value = azurerm_kubernetes_cluster.sandbox.name
}

output "budget_name" {
  value = azurerm_consumption_budget_resource_group.guardrail.name
}

output "budget_amount_usd" {
  value = azurerm_consumption_budget_resource_group.guardrail.amount
}

output "get_credentials_command" {
  value = "az aks get-credentials --resource-group ${azurerm_resource_group.sandbox.name} --name ${azurerm_kubernetes_cluster.sandbox.name}"
}
