data "azurerm_resource_group" "this" {
  name = var.resource_group_name
}

data "azurerm_log_analytics_workspace" "this" {
  name                = var.log_analytics_workspace_name
  resource_group_name = data.azurerm_resource_group.this.name
}

data "azurerm_cognitive_account" "model" {
  name                = var.openai_account_name
  resource_group_name = data.azurerm_resource_group.this.name
}

# Global names (registry, storage, database server) need a stable random suffix.
resource "random_string" "suffix" {
  length  = 5
  upper   = false
  special = false
}

resource "random_password" "postgres" {
  length  = 32
  special = false # goes into a connection URL
}

resource "random_password" "neo4j" {
  length  = 32
  special = false
}

resource "random_password" "admin" {
  length  = 20
  special = false
}

locals {
  location = data.azurerm_resource_group.this.location
  rg       = data.azurerm_resource_group.this.name
  tags     = var.tags

  base    = "${var.name_prefix}-${random_string.suffix.result}"
  compact = "${var.name_prefix}${random_string.suffix.result}"

  admin_password = var.admin_password != "" ? var.admin_password : random_password.admin.result

  # The Azure OpenAI endpoint of the Foundry account, e.g. https://ledger-lens.openai.azure.com/
  openai_endpoint = "https://${data.azurerm_cognitive_account.model.name}.openai.azure.com/"

  # Everything that goes into the image. A change here rebuilds it.
  repo_root = abspath("${path.root}/../..")
  source_globs = [
    "service/**",
    "contract/**",
    "blocks/**",
    "usecase/**",
    "graph/**",
    "research/*.py",
    "research/*.md",
    "docs/**",
    "problem-statement/**",
    "data/generate.py",
    "data/gen/**",
    "data/templates/**",
    "frontend/src/**",
    "frontend/public/**",
    "frontend/index.html",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/vite.config.ts",
    "frontend/tsconfig*.json",
    "pyproject.toml",
    "uv.lock",
    "deploy/docker/**",
    ".dockerignore",
  ]
  source_files = sort(distinct(flatten([
    for g in local.source_globs : tolist(fileset(local.repo_root, g))
  ])))
  source_files_clean = [for f in local.source_files : f if !strcontains(f, "__pycache__")]
  source_hash = sha1(join("", concat(
    [for f in local.source_files_clean : filesha1("${local.repo_root}/${f}")],
    [tostring(var.data_seed)],
  )))
  image_tag = var.image_tag_override != "" ? var.image_tag_override : substr(local.source_hash, 0, 12)

  # What the running image was built from, e.g. 3f9c1a2b7d10 or 3f9c1a2b7d10-dirty
  commit = "${var.git_sha}${var.git_dirty ? "-dirty" : ""}"
}

module "registry" {
  source = "./modules/registry"

  name                = "${local.compact}acr"
  resource_group_name = local.rg
  location            = local.location
  tags                = local.tags
}

module "storage" {
  source = "./modules/storage"

  name                = "${local.compact}st"
  resource_group_name = local.rg
  location            = local.location
  tags                = local.tags
  shares              = concat(["outbox", "runs"], var.enable_neo4j && var.neo4j_persistent ? ["neo4j"] : [])
}

module "database" {
  source = "./modules/database"

  server_name         = "${local.base}-pg-${var.database_location}"
  resource_group_name = local.rg
  location            = var.database_location
  zone                = var.database_zone
  tags                = local.tags
  admin_login         = "shelfguard"
  admin_password      = random_password.postgres.result
  sku_name            = var.postgres_sku
  storage_mb          = var.postgres_storage_mb
  databases           = ["shelfguard_app", "shelfguard_warehouse"]
  allowed_ips         = var.postgres_allowed_ips
}

module "platform" {
  source = "./modules/platform"

  name                       = "${local.base}-env"
  resource_group_name        = local.rg
  location                   = local.location
  tags                       = local.tags
  log_analytics_workspace_id = data.azurerm_log_analytics_workspace.this.id
  storage_account_name       = module.storage.account_name
  storage_account_key        = module.storage.primary_access_key
  share_names                = module.storage.share_names
}

module "graph" {
  count  = var.enable_neo4j ? 1 : 0
  source = "./modules/graph"

  name                         = "${var.name_prefix}-neo4j"
  resource_group_name          = local.rg
  container_app_environment_id = module.platform.environment_id
  tags                         = local.tags
  password                     = random_password.neo4j.result
  persistent                   = var.neo4j_persistent
}

# Build the image in Azure Container Registry (no local Docker needed). Needs the az CLI,
# signed in to the same subscription. Re-runs only when the source hash changes.
resource "terraform_data" "image" {
  # Skipped on a rollback: the image already exists in the registry.
  count = var.image_tag_override == "" ? 1 : 0

  triggers_replace = [local.source_hash, local.commit, module.registry.name]

  provisioner "local-exec" {
    working_dir = local.repo_root
    command     = <<-EOT
      az acr build --subscription ${var.subscription_id} --registry ${module.registry.name} \
        --image shelfguard:${local.image_tag} \
        --image shelfguard:git-${local.commit} \
        --build-arg DATA_SEED=${var.data_seed} \
        --build-arg GIT_COMMIT=${local.commit} \
        --file deploy/docker/Dockerfile .
    EOT
  }
}

module "web_app" {
  source = "./modules/web_app"

  name                         = "${var.name_prefix}-web"
  resource_group_name          = local.rg
  container_app_environment_id = module.platform.environment_id
  environment_default_domain   = module.platform.default_domain
  tags                         = local.tags

  image = "${module.registry.login_server}/shelfguard:${local.image_tag}"
  registry = {
    server   = module.registry.login_server
    username = module.registry.admin_username
    password = module.registry.admin_password
  }

  cpu    = var.app_cpu
  memory = var.app_memory

  volumes = {
    outbox = { share = "outbox", mount_path = "/app/outbox" }
    runs   = { share = "runs", mount_path = "/app/runs" }
  }

  env = merge(
    {
      APP_SIGN_IN           = "password"
      APP_COOKIE_SECURE     = "true"
      APP_SESSION_HOURS     = "8"
      EMAIL_MODE            = var.email_mode
      ADMIN_EMAIL           = var.admin_email
      ADMIN_NAME            = var.admin_name
      MODEL_PROVIDER        = "azure"
      MODEL_ID              = var.model_deployment
      AZURE_OPENAI_ENDPOINT = local.openai_endpoint
      DEPLOYED_COMMIT       = local.commit
    },
    var.model_price_per_mtok != "" ? { MODEL_PRICE_PER_MTOK = var.model_price_per_mtok } : {},
    var.model_budget_usd != "" ? { MODEL_BUDGET_USD = var.model_budget_usd } : {},
    var.enable_neo4j ? {
      NEO4J_URI  = module.graph[0].bolt_uri
      NEO4J_USER = "neo4j"
    } : {},
    var.email_mode == "smtp" ? {
      SMTP_HOST        = var.smtp.host
      SMTP_PORT        = tostring(var.smtp.port)
      SMTP_USER        = var.smtp.user
      SMTP_FROM        = var.smtp.from
      EMAIL_ALLOWED_TO = var.smtp.allowed_to
    } : {},
  )

  secrets = merge(
    {
      APP_DATABASE_URL       = module.database.connection_urls["shelfguard_app"]
      WAREHOUSE_DATABASE_URL = module.database.connection_urls["shelfguard_warehouse"]
      AZURE_OPENAI_API_KEY   = data.azurerm_cognitive_account.model.primary_access_key
      ADMIN_PASSWORD         = local.admin_password
    },
    var.enable_neo4j ? { NEO4J_PASSWORD = random_password.neo4j.result } : {},
    var.email_mode == "smtp" ? { SMTP_PASSWORD = var.smtp_password } : {},
  )

  depends_on = [terraform_data.image, module.database]
}
