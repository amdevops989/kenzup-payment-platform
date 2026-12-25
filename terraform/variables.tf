variable "aws_region" {
  type    = string
  default = "eu-west-1"
}

variable "environment" {
  type    = string
  default = "prod"
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "eks_node_security_group_id" {
  type        = string
  description = "Security group ID of EKS worker nodes (api & worker pods)"
}
variable "redis_auth_token" { 
  type = string
  sensitive = true
   }
variable "rds_password" {
  type      = string
  sensitive = true
}

variable "db_name" {
  type    = string
  default = "kenzup"
}

variable "db_username" {
  type    = string
  default = "kenzup_app"
}

variable "db_instance_class" {
  type    = string
  default = "db.r6g.large"
}

variable "redshift_admin_username" {
  type    = string
  default = "admin"
}

variable "redshift_base_capacity_rpu" {
  type    = number
  default = 32
}

variable "redshift_max_capacity_rpu" {
  type    = number
  default = 128
}

variable "dms_replication_instance_class" {
  type    = string
  default = "dms.r6i.large"
}