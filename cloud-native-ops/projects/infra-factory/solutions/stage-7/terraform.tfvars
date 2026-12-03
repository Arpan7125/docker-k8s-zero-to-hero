environments = {
  dev     = { pod_limit = 6, replicas = 1 }
  staging = { pod_limit = 10, replicas = 2 }
  prod    = { pod_limit = 20, replicas = 3 }
}
