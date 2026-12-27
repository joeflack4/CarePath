variable "namespace" {
  type = string
}

variable "cluster_name" {
  type = string
}

variable "aws_region" {
  description = "Region of the cluster and of the secrets' parameters"
  type        = string
}

variable "secrets_init_image" {
  description = "AWS CLI image that reads each workload's secrets before it starts. Pinned by digest"
  type        = string
  default     = "public.ecr.aws/aws-cli/aws-cli:2.44.8@sha256:907b541299a1205cec6fb80ac7c4aec3c7bff7159b1cf5e2241a03fe253e60a1"
}

variable "workloads" {
  description = "The deployments to make, by name"
  type = map(object({
    part         = string # "app", "agents" or "ingestion", as a label
    image        = string
    uid          = number # The image's user. Never 0
    command      = optional(list(string))
    env          = optional(map(string), {}) # Never a secret
    secrets      = optional(map(string), {}) # Setting -> parameter's name
    policy       = optional(string)          # Another IAM policy for its role, as JSON
    port         = optional(number)
    health_port  = optional(number) # If it isn't `port`
    health_path  = optional(string) # Without one, the probe only connects
    ready_path   = optional(string)
    config_maps  = optional(map(string), {}) # Config map's name -> where it's mounted
    claim        = optional(object({ name = string, path = string }))
    replicas     = optional(number, 1)
    recreate     = optional(bool, false) # Stop the old pod before the new one starts
    cpu          = optional(string, "100m")
    memory       = optional(string, "256Mi")
    cpu_limit    = optional(string, "500m")
    memory_limit = optional(string, "512Mi")
    # For a part without a port: a command in the container that fails when it's not well
    probe_command = optional(list(string))
    identity_only = optional(bool, false) # Only the service account and role, for a job. No deployment
  }))

  validation {
    condition     = alltrue([for workload in values(var.workloads) : workload.uid != 0])
    error_message = "No workload runs as root."
  }
}
