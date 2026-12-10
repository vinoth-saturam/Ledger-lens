# Admin credentials are on because Contributor cannot assign the AcrPull role to a
# managed identity. With Owner or User Access Administrator, switch to managed identity.
resource "azurerm_container_registry" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = "Basic"
  admin_enabled       = true
  tags                = var.tags
}
