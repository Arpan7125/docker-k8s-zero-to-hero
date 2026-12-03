terraform {
  required_version = ">= 1.5.0"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.35"
    }
  }

  # Terraform's memory now lives in a Secret INSIDE the cluster (namespace tfstate), with a Lease as the lock.
  backend "kubernetes" {
    secret_suffix = "chai"
    namespace     = "tfstate"
    config_path   = "~/.kube/config"
  }
}

provider "kubernetes" {
  config_path = "~/.kube/config"
}
