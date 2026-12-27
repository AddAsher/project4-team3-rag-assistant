variable "alert_email" {
  description = "Gets the budget alerts."
  type        = string
  sensitive   = true
}

variable "region" {
  description = "AWS region. Its zones a and b must exist."
  type        = string
  default     = "eu-west-1"
}

variable "name" {
  description = "Start of the name of every resource."
  type        = string
  default     = "p4-rag-dev"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,24}$", var.name))
    error_message = "Use 3 to 25 lowercase letters, digits and dashes."
  }
}

variable "monthly_limit_usd" {
  description = "Monthly budget. Going over it sends an email, but stops nothing."
  type        = number
  default     = 50
}

variable "network_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "kubernetes_version" {
  description = "A version in standard support on EKS; older ones cost more."
  type        = string
  default     = "1.35"
}

variable "api_access_cidrs" {
  description = "Who may reach the Kubernetes API from the internet, for example [\"203.0.113.7/32\"]. Empty: nobody, only from inside the network."
  type        = list(string)
  default     = []

  validation {
    condition     = !contains(var.api_access_cidrs, "0.0.0.0/0")
    error_message = "Don't open the Kubernetes API to the whole internet."
  }
}

variable "node_instance_types" {
  type    = list(string)
  default = ["t3.medium"]
}

variable "node_count" {
  type    = number
  default = 2
}

variable "database_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "kubernetes_namespace" {
  type    = string
  default = "p4-rag"
}

variable "allow_data_deletion" {
  description = "Set to true only to delete everything: removes the protection of the database, documents, images and secrets."
  type        = bool
  default     = false
}
