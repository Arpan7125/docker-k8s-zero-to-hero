locals {
  namespace = "chai-${var.env}"

  labels = {
    "z2h/owner"       = var.owner
    "z2h/cost-center" = var.cost_center
    "z2h/env"         = var.env
  }
}

# The place.
resource "kubernetes_namespace_v1" "env" {
  metadata {
    name   = local.namespace
    labels = local.labels
  }
}

# Fair share: the whole namespace may not run more than this many Pods.
resource "kubernetes_resource_quota_v1" "budget" {
  metadata {
    name      = "environment-budget"
    namespace = kubernetes_namespace_v1.env.metadata[0].name
  }

  spec {
    hard = {
      pods = var.pod_limit
    }
  }

  # After creating a quota the provider waits for the cluster to fill in its numbers. A busy cluster can be slow.
  timeouts {
    create = "5m"
  }
}

# Defaults for a container that forgot to say what it needs, so nothing ever runs with no limits at all.
resource "kubernetes_limit_range_v1" "defaults" {
  metadata {
    name      = "container-defaults"
    namespace = kubernetes_namespace_v1.env.metadata[0].name
  }

  spec {
    limit {
      type = "Container"

      default = {
        memory = "128Mi"
      }

      default_request = {
        cpu    = "25m"
        memory = "48Mi"
      }
    }
  }
}

# Default deny: nobody may talk to Pods in here unless a later rule allows it.
resource "kubernetes_network_policy_v1" "default_deny" {
  metadata {
    name      = "default-deny-ingress"
    namespace = kubernetes_namespace_v1.env.metadata[0].name
  }

  spec {
    pod_selector {}
    policy_types = ["Ingress"]
  }
}
