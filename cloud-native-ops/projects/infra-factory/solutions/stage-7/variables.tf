variable "owner" {
  description = "The team that answers when it breaks."
  type        = string
  default     = "chai-platform-team"
}

variable "cost_center" {
  description = "Who pays for it."
  type        = string
  default     = "CC-1001"
}

variable "environments" {
  description = "The environments to build, and how big each one is."
  type = map(object({
    pod_limit = number
    replicas  = number
  }))
  default = {
    dev = { pod_limit = 6, replicas = 1 }
  }
}

variable "image_repository" {
  description = "Where the app image lives (the registry inside your cluster)."
  type        = string
  default     = "localhost:30500/chai-stall"
}

variable "image_tag" {
  description = "Which version of the app to run. Never use latest."
  type        = string
  default     = "1.5.0"
}
