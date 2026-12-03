locals {
  namespace = "chai-${var.env}"
}

resource "kubernetes_namespace_v1" "env" {
  metadata {
    name = local.namespace

    labels = {
      "z2h/owner"       = var.owner
      "z2h/cost-center" = var.cost_center
      "z2h/env"         = var.env
    }
  }
}
