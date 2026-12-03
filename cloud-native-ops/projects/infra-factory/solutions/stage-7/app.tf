# The application itself, released by Terraform into each environment's namespace.
resource "helm_release" "chai_stall" {
  for_each = var.environments

  name      = "chai-stall"
  namespace = module.environment[each.key].namespace
  chart     = "${path.module}/chart"
  timeout   = 300

  set {
    name  = "image.repository"
    value = var.image_repository
  }

  set {
    name  = "image.tag"
    value = var.image_tag
  }

  set {
    name  = "replicaCount"
    value = each.value.replicas
  }
}
