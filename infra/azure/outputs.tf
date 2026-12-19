output "resource_group_name" {
  description = "Azure Resource Group containing all ExamVault resources."
  value       = azurerm_resource_group.main.name
}

output "vm_public_ip" {
  description = "Static Standard Public IPv4 assigned to the ExamVault Azure VM."
  value       = azurerm_public_ip.vm.ip_address
}

output "vm_fqdn" {
  description = "Stable Azure DNS label FQDN (*.cloudapp.azure.com) for automatic Caddy TLS."
  value       = azurerm_public_ip.vm.fqdn
}

output "ssh_command" {
  description = "SSH command to connect to the ExamVault Azure VM."
  value       = "ssh -i ~/.ssh/examvault_azure ${var.admin_username}@${azurerm_public_ip.vm.fqdn}"
}

output "storage_account_name" {
  description = "Private, versioned Azure Storage Account name (shared keys disabled)."
  value       = azurerm_storage_account.backups.name
}

output "backup_container_name" {
  description = "Private Azure Blob container name for ExamVault backups."
  value       = azurerm_storage_container.backups.name
}

output "app_url" {
  description = "Public HTTPS URL for ExamVault on Azure."
  value       = "https://${azurerm_public_ip.vm.fqdn}"
}

output "mcp_url" {
  description = "Authenticated HTTPS MCP Streamable HTTP endpoint on Azure."
  value       = "https://${azurerm_public_ip.vm.fqdn}/mcp"
}

output "data_disk_id" {
  description = "Resource ID of the persistent Standard SSD data disk (for Z5 snapshot drills)."
  value       = azurerm_managed_disk.data.id
}
