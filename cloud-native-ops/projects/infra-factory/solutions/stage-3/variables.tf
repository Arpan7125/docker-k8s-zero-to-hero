variable "env" {
  description = "Which environment this is: dev, staging or prod."
  type        = string
  default     = "dev"
}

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

variable "pod_limit" {
  description = "The most Pods this environment may run at the same time."
  type        = number
  default     = 6
}
