variable "subscription_id" {
  description = "Subscription that holds the resource group (agentic ai apps demo 2)."
  type        = string
  default     = "c13edc96-9b36-40ad-b0f3-6111336ca4bd"
}

variable "resource_group_name" {
  description = "Existing resource group. Terraform does not create or delete it."
  type        = string
  default     = "rg-hack-ledger-lens"
}

variable "name_prefix" {
  description = "Short lowercase prefix for every resource name."
  type        = string
  default     = "shelfguard"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{2,11}$", var.name_prefix))
    error_message = "Use 3 to 12 lowercase letters and digits, starting with a letter."
  }
}

variable "tags" {
  description = "Tags on every resource."
  type        = map(string)
  default = {
    project = "ledger-lens"
    app     = "shelfguard"
    event   = "gradient-2026"
  }
}

# --- Resources that already exist in the group and are reused ---------------------------

variable "log_analytics_workspace_name" {
  description = "Existing Log Analytics workspace for the Container Apps logs."
  type        = string
  default     = "log-ledger-lens-d67u5ombu2doo"
}

variable "openai_account_name" {
  description = "Existing Azure AI Foundry / OpenAI account that holds the model deployment."
  type        = string
  default     = "ledger-lens"
}

variable "model_deployment" {
  description = "Deployment name on that account. Becomes MODEL_ID."
  type        = string
  default     = "gpt-6.2-sol"
}

variable "model_price_per_mtok" {
  description = "\"input,output\" US dollars per million tokens, so cost per run is right. Empty = placeholder price."
  type        = string
  default     = ""
}

variable "model_budget_usd" {
  description = "Spending cap for one run, in US dollars. Empty = the app's default (2.00)."
  type        = string
  default     = ""
}

# --- Web app ------------------------------------------------------------------------------

variable "app_cpu" {
  type    = number
  default = 1
}

variable "app_memory" {
  description = "Memory for the web container, e.g. 2Gi."
  type        = string
  default     = "2Gi"
}

variable "data_seed" {
  description = "Seed for the made-up dataset baked into the image."
  type        = number
  default     = 42
}

variable "admin_email" {
  description = "First admin account, created once at start-up if it does not exist."
  type        = string
}

variable "admin_name" {
  type    = string
  default = "Administrator"
}

variable "admin_password" {
  description = "Password for the first admin (10+ characters). Empty = generate one (see the admin_password output)."
  type        = string
  default     = ""
  sensitive   = true
}

# --- Optional parts -----------------------------------------------------------------------

variable "enable_neo4j" {
  description = "Run Neo4j (the knowledge graph) as a private container app. The app works without it."
  type        = bool
  default     = true
}

variable "neo4j_persistent" {
  description = "Keep Neo4j data on an Azure Files share. Off by default: the graph is rebuilt from the data, and Neo4j on SMB shares can fail on file locking."
  type        = bool
  default     = false
}

variable "email_mode" {
  description = "outbox (default, nothing is sent) or smtp."
  type        = string
  default     = "outbox"

  validation {
    condition     = contains(["outbox", "smtp"], var.email_mode)
    error_message = "email_mode is outbox or smtp."
  }
}

variable "smtp" {
  description = "Only used when email_mode = smtp. The password is smtp_password."
  type = object({
    host       = string
    port       = number
    user       = string
    from       = string
    allowed_to = string
  })
  default = {
    host       = ""
    port       = 587
    user       = ""
    from       = ""
    allowed_to = ""
  }
}

variable "smtp_password" {
  type      = string
  default   = ""
  sensitive = true
}

# --- Database -----------------------------------------------------------------------------

variable "database_location" {
  description = "Region for PostgreSQL. eastus offers no PostgreSQL Flexible Server capacity to this subscription, so it goes to centralus (eastus2 also rejects B1ms for it)."
  type        = string
  default     = "centralus"
}

variable "database_zone" {
  description = "Availability zone for PostgreSQL. null lets Azure choose."
  type        = string
  default     = null
}

variable "postgres_sku" {
  type    = string
  default = "B_Standard_B1ms"
}

variable "postgres_storage_mb" {
  type    = number
  default = 32768
}

variable "postgres_allowed_ips" {
  description = "Extra client IPs allowed through the PostgreSQL firewall (your own, for psql). The web app is allowed separately."
  type        = map(string)
  default     = {}
}

# --- Release traceability and rollback ----------------------------------------------------

variable "git_sha" {
  description = "Commit the image is built from. deploy.sh sets it (TF_VAR_git_sha); it ends up in the image label, an extra image tag and the DEPLOYED_COMMIT setting."
  type        = string
  default     = "unknown"
}

variable "git_dirty" {
  description = "True when the working tree has uncommitted changes. deploy.sh sets it."
  type        = bool
  default     = false
}

variable "image_tag_override" {
  description = "Roll back: deploy this existing image tag from the registry and skip the build. Empty = build and deploy the current source. See scripts/rollback.sh."
  type        = string
  default     = ""
}
