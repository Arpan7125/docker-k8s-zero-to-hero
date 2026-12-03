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
  }))
  default = {
    dev = { pod_limit = 6 }
  }
}
