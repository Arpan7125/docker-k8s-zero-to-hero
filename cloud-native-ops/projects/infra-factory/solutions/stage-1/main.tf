terraform {
  required_version = ">= 1.5.0"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.35"
    }
  }
}

provider "kubernetes" {
  config_path = "~/.kube/config"
}

resource "kubernetes_namespace_v1" "env" {
  metadata {
    name = "chai-dev"

    labels = {
      "z2h/owner"       = "chai-platform-team"
      "z2h/cost-center" = "CC-1001"
      "z2h/env"         = "dev"
    }
  }
}
