output "name" { value = azurerm_container_app.web.name }
output "url" { value = "https://${local.fqdn}" }
