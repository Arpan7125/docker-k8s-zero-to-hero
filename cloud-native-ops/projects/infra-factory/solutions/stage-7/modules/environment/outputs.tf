output "namespace" {
  description = "The namespace this module manages."
  value       = kubernetes_namespace_v1.env.metadata[0].name
}
