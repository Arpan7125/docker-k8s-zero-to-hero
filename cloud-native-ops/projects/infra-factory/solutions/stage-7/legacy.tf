# A colleague created this namespace by hand with kubectl. "import" tells Terraform: this already exists, take it over.
import {
  to = kubernetes_namespace_v1.legacy
  id = "chai-legacy"
}

resource "kubernetes_namespace_v1" "legacy" {
  metadata {
    name = "chai-legacy"

    labels = {
      "z2h/owner"       = var.owner
      "z2h/cost-center" = var.cost_center
      "z2h/env"         = "legacy"
    }
  }
}
