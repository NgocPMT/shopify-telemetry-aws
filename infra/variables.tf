variable "aws_region" {
  type    = string
  default = "ap-southeast-2"
}

variable "frontend_bucket_name" {
  type        = string
  description = "Globally unique S3 bucket name hosting the frontend build"
}

variable "domain_name" {
  type        = string
  default     = "emercard.id.vn"
  description = "primary web domain"
}

variable "project_name" {
  type        = string
  default     = "shopify-telemetry"
  description = "Prefix used for resource names and tags"
}

variable "vpc_cidr" {
  type        = string
  default     = "10.0.0.0/16"
  description = "IPv4 CIDR block for the primary VPC"
}

variable "backend_ami_id" {
  type        = string
  default     = "ami-031c1a23348f213ed"
  description = "Ubuntu Server 24.04 LTS ARM64 AMI ID in ap-southeast-2"
}

variable "backend_instance_type" {
  type        = string
  default     = "t4g.small"
  description = "EC2 instance type for the backend K3s node"
}

variable "backend_root_volume_size" {
  type        = number
  default     = 20
  description = "Root EBS volume size (GiB) for the backend EC2 instance"
}

variable "backend_ssh_public_key" {
  type        = string
  default     = null
  description = "Optional SSH public key for the backend EC2 instance"
}

variable "rds_engine_version" {
  type        = string
  default     = "17.10"
  description = "PostgreSQL engine version for RDS"
}

variable "rds_instance_class" {
  type        = string
  default     = "db.t4g.micro"
  description = "RDS DB instance class"
}

variable "rds_allocated_storage" {
  type        = number
  default     = 20
  description = "Initial allocated storage in GiB for RDS"
}

variable "rds_max_allocated_storage" {
  type        = number
  default     = 50
  description = "Maximum storage autoscaling limit in GiB for RDS"
}

variable "rds_db_name" {
  type        = string
  default     = "shopify_telemetry"
  description = "Initial database name created in RDS"
}

variable "rds_username" {
  type        = string
  default     = "shopify"
  description = "Master username for RDS"
}

variable "rds_password" {
  type        = string
  sensitive   = true
  description = "Master password for RDS"
}

variable "shopify_shop_domain" {
  type        = string
  description = "Shopify store domain (e.g., my-store.myshopify.com)"
}

variable "shopify_client_id" {
  type        = string
  description = "Shopify Dev Dashboard app client ID"
}

variable "shopify_client_secret" {
  type        = string
  sensitive   = true
  description = "Shopify Dev Dashboard app client secret"
}

variable "shopify_api_version" {
  type        = string
  default     = "2026-10"
  description = "Shopify Admin GraphQL API version"
}

variable "sync_secret" {
  type        = string
  sensitive   = true
  description = "Shared secret for X-Sync-Secret header on /api/sync"
}

variable "alert_email" {
  type        = string
  default     = null
  description = "Optional email address subscribed to CloudWatch alarm SNS topics"

  validation {
    condition     = var.alert_email == null || can(regex("^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$", var.alert_email))
    error_message = "alert_email must be null or a valid email address."
  }
}
