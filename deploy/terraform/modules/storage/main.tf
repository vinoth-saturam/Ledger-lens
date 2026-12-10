# Azure Files shares for what must outlive a container: the outbox (dispute packs,
# notification emails) and the run records.
resource "azurerm_storage_account" "this" {
  name                            = var.name
  resource_group_name             = var.resource_group_name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = true # Container Apps mounts shares with the account key
  tags                            = var.tags
}

resource "azurerm_storage_share" "this" {
  for_each           = toset(var.shares)
  name               = each.key
  storage_account_id = azurerm_storage_account.this.id
  quota              = 20
}
