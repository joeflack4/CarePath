# Demo Environment Variables. No secrets: see 'Secrets' in docs/deploy.md

variable "aws_account_id" {
  description = "The only account that this may change. No default: the Makefile gives DEPLOY_AWS_ACCOUNT_ID"
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "An AWS account id has 12 digits."
  }
}

variable "admin_cidrs" {
  description = "Addresses that may reach the cluster's API from the internet, such as [\"203.0.113.7/32\"]. No default"
  type        = list(string)

  validation {
    condition     = length(var.admin_cidrs) > 0 && alltrue([for cidr in var.admin_cidrs : can(cidrnetmask(cidr)) && try(tonumber(split("/", cidr)[1]) >= 8, false)])
    error_message = "Give your own address, such as [\"203.0.113.7/32\"]. The whole internet (0.0.0.0/0) isn't accepted."
  }
}

# The two choices. null: as the aws deployment's runs_on in deploy/targets.json, which is where to change them
variable "app_runs_on" {
  description = "cloudrun or eks"
  type        = string
  default     = null
}

variable "agents_run_on" {
  description = "cloudrun or aws"
  type        = string
  default     = null
}

# The data hub (docs/design-data-hub.md): where it runs, and whether it does. null: as targets.json
variable "ingestion_runs_on" {
  description = "cloudrun or eks"
  type        = string
  default     = null
}

variable "ingestion_enabled" {
  type    = bool
  default = null
}

variable "mongodb" {
  description = "in_cluster: a MongoDB pod with a disk. external: the cluster that MONGODB_URI names, such as Atlas. null: as targets.json"
  type        = string
  default     = null

  validation {
    condition     = var.mongodb == null || contains(["in_cluster", "external"], coalesce(var.mongodb, "-"))
    error_message = "mongodb is in_cluster or external."
  }
}

variable "app_tools_url" {
  description = "For agents on AWS and the app on Cloud Run: the app's https address ending in /agent-tools"
  type        = string
  default     = ""
}

variable "agent_service_url" {
  description = "For the app on EKS and agents on Cloud Run: the agent service's https address"
  type        = string
  default     = ""
}

variable "image_tag" {
  description = "The images' tag. The Makefile gives the commit, so a new image starts new pods"
  type        = string
  default     = "latest"
}

variable "environment" {
  type    = string
  default = "demo"
}

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "name_prefix" {
  description = "Prefix for resource names. Short: load balancer names have 32 characters at most"
  type        = string
  default     = "carepath-demo"
}

variable "vpc_cidr" {
  type    = string
  default = "10.0.0.0/16"
}

variable "az_count" {
  type    = number
  default = 2
}

variable "single_nat_gateway" {
  type    = bool
  default = true
}

variable "cluster_name" {
  type    = string
  default = "carepath-demo-eks"
}

variable "cluster_version" {
  description = "Kubernetes version. 1.36 has standard support until 2027-08-02"
  type        = string
  default     = "1.36"
}

variable "node_instance_types" {
  type    = list(string)
  default = ["t3.large"]
}

variable "node_desired_size" {
  description = "null: 1, or 2 with the data hub on EKS"
  type        = number
  default     = null
}

variable "node_min_size" {
  type    = number
  default = 1
}

variable "node_max_size" {
  description = "null: 2, or 3 with the data hub on EKS"
  type        = number
  default     = null
}

variable "node_capacity_type" {
  description = "ON_DEMAND or SPOT (cheaper, and a different quota)"
  type        = string
  default     = "ON_DEMAND"
}

variable "app_namespace" {
  type    = string
  default = "carepath-demo"
}

variable "bedrock_model" {
  description = "The agent's model: a global inference profile. As BEDROCK_MODEL in config.yaml"
  type        = string
  default     = "global.amazon.nova-2-lite-v1:0"
}

variable "bedrock_region" {
  description = "Where Bedrock is called. null: aws_region"
  type        = string
  default     = null
}

variable "deletion_protection" {
  description = "Refuse to delete Temporal's database"
  type        = bool
  default     = false
}

variable "google_to_bedrock_service_account_id" {
  description = "Empty: off. A Google service account's numeric unique id: it may call the model with no stored AWS key"
  type        = string
  default     = ""
}

variable "targets_file" {
  description = "Only for \"terraform test\", which reads a copy with the switch on. null: deploy/targets.json"
  type        = string
  default     = null
}

variable "public_address" {
  description = "Whether CloudFront gives the deployment a public address. AWS doesn't allow it for an account that isn't verified. If false, `make aws-tunnel` opens the app on this computer"
  type        = bool
  default     = true
}
