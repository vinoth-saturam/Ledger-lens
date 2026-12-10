variable "name" { type = string }
variable "resource_group_name" { type = string }
variable "container_app_environment_id" { type = string }
variable "environment_default_domain" { type = string }
variable "tags" { type = map(string) }
variable "image" { type = string }
variable "registry" {
  type = object({
    server   = string
    username = string
    password = string
  })
  sensitive = true
}
variable "cpu" { type = number }
variable "memory" { type = string }
variable "env" { type = map(string) }
variable "secrets" {
  type      = map(string)
  sensitive = true
}
variable "volumes" {
  type = map(object({
    share      = string
    mount_path = string
  }))
}
