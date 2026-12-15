output "app_url" {
  description = "Open this in a browser."
  value       = module.web_app.url
}

output "admin_email" {
  value = var.admin_email
}

output "admin_password" {
  description = "terraform output -raw admin_password"
  value       = local.admin_password
  sensitive   = true
}

output "registry" {
  value = module.registry.login_server
}

output "image" {
  value = "${module.registry.login_server}/shelfguard:${local.image_tag}"
}

output "postgres_host" {
  value = module.database.fqdn
}

output "neo4j_bolt_uri" {
  description = "Private: reachable only from inside the Container Apps environment."
  value       = var.enable_neo4j ? module.graph[0].bolt_uri : null
}

output "log_query_hint" {
  value = "az containerapp logs show -g ${local.rg} -n ${module.web_app.name} --follow"
}

output "registry_name" {
  description = "Registry name (used by scripts/rollback.sh)."
  value       = module.registry.name
}

output "deployed_commit" {
  description = "Commit the live image was built from; -dirty means uncommitted changes were included."
  value       = local.commit
}

output "resource_group_name" {
  value = local.rg
}

output "web_app_name" {
  value = module.web_app.name
}
