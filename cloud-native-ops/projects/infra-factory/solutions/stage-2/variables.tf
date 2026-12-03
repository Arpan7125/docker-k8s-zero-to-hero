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
