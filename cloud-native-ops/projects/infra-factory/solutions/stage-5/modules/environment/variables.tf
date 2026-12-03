variable "env" {
  description = "Which environment this is: dev, staging or prod."
  type        = string
}

variable "owner" {
  description = "The team that answers when it breaks."
  type        = string
}

variable "cost_center" {
  description = "Who pays for it."
  type        = string
}

variable "pod_limit" {
  description = "The most Pods this environment may run at the same time."
  type        = number
}
