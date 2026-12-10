locals {
  fqdn = "${var.name}.${var.environment_default_domain}"

  # Container Apps secret names: lowercase letters, digits and hyphens.
  secret_names = { for k in nonsensitive(keys(var.secrets)) : k => lower(replace(k, "_", "-")) }

  base_env = {
    APP_ALLOWED_HOSTS   = local.fqdn
    APP_ALLOWED_ORIGINS = "https://${local.fqdn}"
  }
}

resource "azurerm_container_app" "web" {
  name                         = var.name
  container_app_environment_id = var.container_app_environment_id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  # Azure adds a default "Consumption" workload profile after create; ignore it.
  lifecycle {
    ignore_changes = [workload_profile_name]
  }

  registry {
    server               = var.registry.server
    username             = var.registry.username
    password_secret_name = "registry-password"
  }

  secret {
    name  = "registry-password"
    value = var.registry.password
  }

  dynamic "secret" {
    for_each = local.secret_names
    content {
      name  = secret.value
      value = var.secrets[secret.key]
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    transport        = "auto"

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    # One replica: runs, schedules and sandbox state live inside the process.
    min_replicas = 1
    max_replicas = 1

    dynamic "volume" {
      for_each = var.volumes
      content {
        name          = volume.key
        storage_type  = "AzureFile"
        storage_name  = volume.value.share
        mount_options = "uid=10001,gid=10001,dir_mode=0775,file_mode=0664"
      }
    }

    container {
      name   = "web"
      image  = var.image
      cpu    = var.cpu
      memory = var.memory

      dynamic "env" {
        for_each = merge(local.base_env, var.env)
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.secret_names
        content {
          name        = env.key
          secret_name = env.value
        }
      }

      dynamic "volume_mounts" {
        for_each = var.volumes
        content {
          name = volume_mounts.key
          path = volume_mounts.value.mount_path
        }
      }

      # TCP probes: the app only answers its own host name, which a probe does not send.
      startup_probe {
        transport               = "TCP"
        port                    = 8000
        interval_seconds        = 5
        failure_count_threshold = 60 # migrations and start-up take a while
      }

      liveness_probe {
        transport               = "TCP"
        port                    = 8000
        interval_seconds        = 20
        failure_count_threshold = 3
      }
    }
  }
}
