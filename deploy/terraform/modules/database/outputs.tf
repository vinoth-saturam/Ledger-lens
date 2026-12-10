output "fqdn" { value = azurerm_postgresql_flexible_server.this.fqdn }

# postgresql://user:password@host:5432/<db>?sslmode=require, one per database
output "connection_urls" {
  sensitive = true
  value = {
    for name in var.databases :
    name => "postgresql://${var.admin_login}:${var.admin_password}@${azurerm_postgresql_flexible_server.this.fqdn}:5432/${name}?sslmode=require"
  }
  depends_on = [azurerm_postgresql_flexible_server_database.this]
}
