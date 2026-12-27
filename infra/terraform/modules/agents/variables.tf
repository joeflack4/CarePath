variable "name_prefix" {
  type = string
}

variable "namespace" {
  type = string
}

variable "cluster_name" {
  type = string
}

variable "aws_region" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "vpc_cidr" {
  type = string
}

variable "private_subnet_ids" {
  type = list(string)
}

variable "node_security_group_id" {
  type = string
}

variable "agents_image" {
  type = string
}

variable "secrets" {
  description = "For agents-api, agents-worker and temporal: setting -> parameter's name, from deploy/aws-secrets.json"
  type        = map(map(string))
}

variable "tools_url" {
  description = "The app's address for tools, ending in /agent-tools"
  type        = string
}

variable "bedrock_model" {
  description = "A global inference profile's id"
  type        = string

  validation {
    condition     = startswith(var.bedrock_model, "global.")
    error_message = "The permissions are written for a global inference profile: an id that starts with \"global.\"."
  }
}

variable "bedrock_region" {
  type = string
}

variable "deletion_protection" {
  description = "Refuse to delete the database"
  type        = bool
  default     = false
}

variable "database_password_version" {
  description = "Raise it after a new password in Parameter Store, so that the database gets it"
  type        = number
  default     = 1
}

variable "public" {
  description = "Whether the front door reaches agents-api: only for an app that isn't in this cluster"
  type        = bool
}
