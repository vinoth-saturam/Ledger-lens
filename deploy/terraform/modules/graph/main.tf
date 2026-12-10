# Neo4j, the knowledge graph. Private: TCP ingress inside the Container Apps environment only,
# so the web app reaches it at bolt://<name>:7687 and nothing outside can.
resource "azurerm_container_app" "neo4j" {
  name                         = var.name
  container_app_environment_id = var.container_app_environment_id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  # Azure adds a default "Consumption" workload profile after create; ignore it.
  lifecycle {
    ignore_changes = [workload_profile_name]
  }

  secret {
    name  = "neo4j-auth"
    value = "neo4j/${var.password}"
  }

  ingress {
    external_enabled = false
    transport        = "tcp"
    target_port      = 7687
    exposed_port     = 7687

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1
    max_replicas = 1

    dynamic "volume" {
      for_each = var.persistent ? [1] : []
      content {
        name          = "data"
        storage_type  = "AzureFile"
        storage_name  = "neo4j"
        mount_options = "uid=7474,gid=7474,dir_mode=0777,file_mode=0666,nobrl,mfsymlinks,cache=none"
      }
    }

    container {
      name   = "neo4j"
      image  = var.image
      cpu    = 1
      memory = "2Gi"

      env {
        name        = "NEO4J_AUTH"
        secret_name = "neo4j-auth"
      }
      env {
        name  = "NEO4J_server_memory_heap_initial__size"
        value = "512M"
      }
      env {
        name  = "NEO4J_server_memory_heap_max__size"
        value = "768M"
      }
      env {
        name  = "NEO4J_server_memory_pagecache_size"
        value = "384M"
      }

      dynamic "volume_mounts" {
        for_each = var.persistent ? [1] : []
        content {
          name = "data"
          path = "/data"
        }
      }
    }
  }
}
