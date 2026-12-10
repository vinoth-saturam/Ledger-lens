variable "name" { type = string }
variable "resource_group_name" { type = string }
variable "container_app_environment_id" { type = string }
variable "tags" { type = map(string) }
variable "password" {
  type      = string
  sensitive = true
}
variable "persistent" { type = bool }
variable "image" {
  type    = string
  default = "docker.io/library/neo4j:5-community"
}
