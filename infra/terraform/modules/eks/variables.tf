# EKS Module Variables

variable "cluster_name" {
  description = "Name of the EKS cluster"
  type        = string
}

variable "cluster_version" {
  description = "Kubernetes version for the EKS cluster"
  type        = string
  default     = "1.36" # Standard support until 2027-08-02
}

variable "vpc_id" {
  description = "ID of the VPC"
  type        = string
}

variable "private_subnet_ids" {
  description = "IDs of private subnets for node placement"
  type        = list(string)
}

variable "public_subnet_ids" {
  description = "IDs of public subnets for load balancers"
  type        = list(string)
}

variable "node_instance_types" {
  description = "Instance types for worker nodes"
  type        = list(string)
  default     = ["t3.large"]
}

variable "node_desired_size" {
  description = "Desired number of worker nodes"
  type        = number
  default     = 1
}

variable "node_min_size" {
  description = "Minimum number of worker nodes"
  type        = number
  default     = 1
}

variable "node_max_size" {
  description = "Maximum number of worker nodes"
  type        = number
  default     = 2
}

variable "node_disk_size" {
  description = "Size of each worker node's disk, in GiB"
  type        = number
  default     = 20
}

variable "node_capacity_type" {
  description = "Capacity type for worker nodes: ON_DEMAND or SPOT"
  type        = string
  default     = "ON_DEMAND"
}

variable "admin_cidrs" {
  description = "Addresses that may reach the cluster's API from the internet, as CIDR blocks. No default"
  type        = list(string)

  validation {
    condition     = length(var.admin_cidrs) > 0 && alltrue([for cidr in var.admin_cidrs : can(cidrnetmask(cidr)) && try(tonumber(split("/", cidr)[1]) >= 8, false)])
    error_message = "Give your own address, such as [\"203.0.113.7/32\"]. The whole internet (0.0.0.0/0) isn't accepted."
  }
}

variable "log_retention_days" {
  description = "How long the cluster's audit log is kept"
  type        = number
  default     = 7
}
