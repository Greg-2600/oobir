variable "aws_region" {
  description = "Region for the Lightsail instance and the GitHub OIDC role."
  type        = string
  default     = "us-east-1"
}

variable "availability_zone" {
  description = "Lightsail availability zone. Confirm it is offered before apply."
  type        = string
  default     = "us-east-1a"
}

variable "instance_name" {
  description = "Lightsail instance name. Copy to LIGHTSAIL_INSTANCE_NAME."
  type        = string
  default     = "oobir"
}

variable "blueprint_id" {
  description = "Lightsail OS blueprint. Confirm with aws lightsail get-blueprints."
  type        = string
  default     = "ubuntu_24_04"
}

variable "bundle_id" {
  description = "Small 2 GB Linux plan with public IPv4. Confirm the id and the $12 price before apply."
  type        = string
  default     = "small_3_0"
}

variable "github_repository" {
  description = "GitHub repository allowed to assume the deploy role."
  type        = string
  default     = "Greg-2600/oobir"
}

variable "github_environment" {
  description = "GitHub environment that must be on the OIDC subject."
  type        = string
  default     = "aws-production"
}

variable "lightsail_policy_scope" {
  description = "instance scopes the policy to this instance ARN. star uses Resource * if Lightsail rejects ARN scoping."
  type        = string
  default     = "instance"

  validation {
    condition     = contains(["instance", "star"], var.lightsail_policy_scope)
    error_message = "lightsail_policy_scope must be instance or star."
  }
}
