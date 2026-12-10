output "environment_id" {
  value      = azurerm_container_app_environment.this.id
  depends_on = [azurerm_container_app_environment_storage.this]
}
output "default_domain" { value = azurerm_container_app_environment.this.default_domain }
