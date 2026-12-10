resource "azurerm_container_app_environment" "this" {
  name                       = var.name
  resource_group_name        = var.resource_group_name
  location                   = var.location
  log_analytics_workspace_id = var.log_analytics_workspace_id
  tags                       = var.tags

  # Azure adds a default "Consumption" workload profile after create; ignore it.
  lifecycle {
    ignore_changes = [workload_profile]
  }
}

# Each Azure Files share becomes a named storage the apps can mount.
resource "azurerm_container_app_environment_storage" "this" {
  for_each                     = toset(var.share_names)
  name                         = each.key
  container_app_environment_id = azurerm_container_app_environment.this.id
  account_name                 = var.storage_account_name
  share_name                   = each.key
  access_key                   = var.storage_account_key
  access_mode                  = "ReadWrite"
}
