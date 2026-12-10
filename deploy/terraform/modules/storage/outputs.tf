output "account_name" { value = azurerm_storage_account.this.name }
output "primary_access_key" {
  value     = azurerm_storage_account.this.primary_access_key
  sensitive = true
}
output "share_names" { value = [for s in azurerm_storage_share.this : s.name] }
