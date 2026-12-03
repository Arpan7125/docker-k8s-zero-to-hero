output "namespace" {
  description = "The namespace Terraform manages."
  value       = kubernetes_namespace_v1.env.metadata[0].name
}
