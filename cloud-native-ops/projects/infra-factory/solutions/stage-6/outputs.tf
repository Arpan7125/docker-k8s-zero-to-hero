output "namespaces" {
  description = "Every environment's namespace."
  value       = { for name, env in module.environment : name => env.namespace }
}
