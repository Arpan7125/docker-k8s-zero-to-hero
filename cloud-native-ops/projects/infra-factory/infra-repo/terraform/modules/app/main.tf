# The application: the SAME Helm chart the pipeline uses, released by Terraform. Terraform decides WHERE and HOW BIG;
# the chart decides what Match Day IS (probes, limits, securityContext).
terraform {
  required_providers {
    helm = { source = "hashicorp/helm" }
  }
}

resource "helm_release" "match_day" {
  name      = "match-day"
  namespace = var.namespace
  chart     = var.chart_path
  wait      = var.wait
  timeout   = 300
  atomic    = false # on a failure we want to SEE the Pods, not have Helm delete the evidence (Lab O03)
  lint      = true

  values = [yamlencode({
    env = var.env # not used by the chart: it lets the policy check know which environment this is
    image = {
      repository = var.image_repo
      tag        = var.image_tag
    }
    replicaCount = var.replicas
    autoscaling = {
      enabled                        = var.autoscaling.enabled
      minReplicas                    = var.autoscaling.min
      maxReplicas                    = var.autoscaling.max
      targetCPUUtilizationPercentage = var.autoscaling.cpu
    }
    podDisruptionBudget = { enabled = var.env == "prod" }
    commonLabels        = var.common_labels
    serviceMonitor      = { enabled = var.monitoring, interval = "10s", labels = { release = "kube-prometheus-stack" } }
    otlpEndpoint        = var.otlp_endpoint
  })]

  # You apply from your laptop (the course folder's chart) AND the pipeline applies from its own workspace (your repo's chart copy).
  # Same chart, different FILE PATH. Without this, each side reports the other's path as "drift" and the drift check cries wolf.
  lifecycle {
    ignore_changes = [chart]
  }
}
