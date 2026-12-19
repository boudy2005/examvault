terraform {
  required_version = ">= 1.5.0"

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
}

provider "azurerm" {
  features {}

  # azurerm v4 requires an explicit subscription_id (from `az account show`).
  subscription_id = var.subscription_id

  # Authenticate storage data-plane operations with Entra ID RBAC (shared keys are disabled).
  storage_use_azuread = true
}
