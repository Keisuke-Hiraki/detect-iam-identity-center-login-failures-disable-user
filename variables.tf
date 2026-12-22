variable "profile" {
  type        = string
  description = "AWS CLI profile"
}

variable "account_id" {
  type        = string
  description = "Expected AWS account ID"
}

variable "region" {
  description = "Primary Region of the Identity Center instance"
  type        = string
  default     = "ap-northeast-1"
}

variable "additional_regions" {
  type    = set(string)
  default = ["us-east-1"]
}

variable "threshold" {
  type    = number
  default = 5
  validation {
    condition     = var.threshold >= 1 && var.threshold <= 100 && floor(var.threshold) == var.threshold
    error_message = "Use an integer between 1 and 100."
  }
}

variable "window_seconds" {
  type    = number
  default = 3600
  validation {
    condition     = var.window_seconds >= 60 && var.window_seconds <= 86400 && floor(var.window_seconds) == var.window_seconds
    error_message = "Use an integer between 60 and 86400."
  }
}

variable "test_email" {
  description = "Optional mailbox controlled by the tester for portal setup"
  type        = string
  default     = null
  sensitive   = true
}
