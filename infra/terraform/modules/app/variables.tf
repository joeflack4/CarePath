variable "namespace" {
  type = string
}

variable "cluster_name" {
  type = string
}

variable "aws_region" {
  type = string
}

variable "db_api_image" {
  type = string
}

variable "chat_api_image" {
  type = string
}

variable "secrets" {
  description = "For each workload: setting -> parameter's name, from deploy/aws-secrets.json"
  type        = map(map(string))
}

variable "app_env" {
  description = "Settings that the APIs get: the env of the deployment in deploy/targets.json, and APP_URL"
  type        = map(string)
  default     = {}
}

variable "mongodb" {
  description = "in_cluster, or external (MONGODB_URI names it)"
  type        = string
}

variable "agent_service_url" {
  description = "Where the agent service is"
  type        = string
}

variable "hub_url" {
  description = "Where the data hub is, in this cluster. Empty: there is none"
  type        = string
  default     = ""
}

variable "disk_tags" {
  description = "Tags for the database's disk"
  type        = map(string)
  default     = {}
}

variable "max_replicas" {
  description = "Most pods of each API. One: the daily limits that protect money are counted in each pod's memory, so a second pod would double them"
  type        = number
  default     = 1
}

variable "log_level" {
  type    = string
  default = "INFO"
}
