# The four things we built in stage 3 now live inside the module. "moved" tells Terraform: same objects, new address.
# Without these, Terraform would DESTROY them and build new ones.
moved {
  from = kubernetes_namespace_v1.env
  to   = module.environment["dev"].kubernetes_namespace_v1.env
}

moved {
  from = kubernetes_resource_quota_v1.budget
  to   = module.environment["dev"].kubernetes_resource_quota_v1.budget
}

moved {
  from = kubernetes_limit_range_v1.defaults
  to   = module.environment["dev"].kubernetes_limit_range_v1.defaults
}

moved {
  from = kubernetes_network_policy_v1.default_deny
  to   = module.environment["dev"].kubernetes_network_policy_v1.default_deny
}
