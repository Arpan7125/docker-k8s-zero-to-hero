# One blueprint (the module), used once per environment in the map.
module "environment" {
  source   = "./modules/environment"
  for_each = var.environments

  env         = each.key
  owner       = var.owner
  cost_center = var.cost_center
  pod_limit   = each.value.pod_limit
}
