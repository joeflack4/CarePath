variable "name_prefix" {
  type = string
}

variable "google_service_account_id" {
  description = "The service account's numeric unique id (gcloud iam service-accounts describe EMAIL --format 'value(uniqueId)')"
  type        = string

  validation {
    condition     = can(regex("^[0-9]{10,30}$", var.google_service_account_id))
    error_message = "Give the account's numeric unique id, not its email."
  }
}

variable "bedrock_model" {
  type = string
}

variable "bedrock_region" {
  type = string
}
