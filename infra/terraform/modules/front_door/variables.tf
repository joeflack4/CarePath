variable "name_prefix" {
  description = "Prefix for names. Short: a load balancer's and a target group's name has 32 characters at most"
  type        = string
}

variable "services" {
  description = "Each service that the front door reaches: its port on the load balancer, its port on the nodes, its health path"
  type        = map(object({ port = number, node_port = number, health_path = string }))
}

variable "frontend" {
  description = "Whether there's a page to serve from S3"
  type        = bool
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

variable "node_autoscaling_group" {
  type = string
}

variable "agent_callbacks" {
  description = "Publish /agent-tools and /agent-model, for an agent service that isn't in the cluster"
  type        = bool
}

variable "public" {
  description = "Whether CloudFront gives it a public address. If not, everything else is still made, and nothing is reachable from the internet"
  type        = bool
  default     = true
}
