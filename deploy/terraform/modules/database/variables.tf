variable "server_name" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "tags" { type = map(string) }
variable "admin_login" { type = string }
variable "admin_password" {
  type      = string
  sensitive = true
}
variable "sku_name" { type = string }
variable "storage_mb" { type = number }
variable "databases" { type = list(string) }
variable "allowed_ips" { type = map(string) }
variable "zone" { type = string }
