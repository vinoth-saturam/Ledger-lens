terraform {
  required_version = ">= 1.6.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Local state by default. For a team, copy backend.tf.example to backend.tf.
}

provider "azurerm" {
  subscription_id = var.subscription_id

  # We are Contributor on one resource group: we cannot register providers
  # (the ones we need are already registered) or create resource groups.
  resource_provider_registrations = "none"

  features {}
}
