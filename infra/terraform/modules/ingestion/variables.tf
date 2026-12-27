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

variable "private_subnet_ids" {
  type = list(string)
}

variable "node_security_group_id" {
  type = string
}

variable "hub_image" {
  type = string
}

variable "airflow_image" {
  type = string
}

variable "secrets" {
  description = "For hub, airflow and ingestion-db-init: setting -> parameter's name, from deploy/aws-secrets.json"
  type        = map(map(string))
}

variable "hub_env" {
  description = "Settings of the hub: ingestion.env of the deployment in deploy/targets.json"
  type        = map(string)
  default     = {}
}

variable "disk_tags" {
  description = "Tags for Kafka's disk"
  type        = map(string)
  default     = {}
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
