resource "aws_db_subnet_group" "kenzup" {
  name       = "kenzup-${var.environment}-rds-subnets"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_parameter_group" "postgres_logical_cdc" {
  name   = "kenzup-${var.environment}-pg16-cdc"
  family = "postgres16"

  parameter {
    name         = "rds.logical_replication"
    value        = "1"
    apply_method = "pending-reboot"
  }
}

resource "aws_db_instance" "payments" {
  identifier     = "kenzup-${var.environment}-payments-pg"
  engine         = "postgres"
  engine_version = "16.6"
  instance_class = var.db_instance_class

  db_name  = var.db_name
  username = var.db_username
  # Let RDS/Secrets Manager rotate master credentials instead of plain-text tfvars
  manage_master_user_password = true

  allocated_storage     = 100
  max_allocated_storage = 500
  storage_type          = "gp3"
  storage_encrypted     = true
  kms_key_id            = aws_kms_key.kenzup.arn

  multi_az               = true
  db_subnet_group_name   = aws_db_subnet_group.kenzup.name
  vpc_security_group_ids = [aws_security_group.rds.id]
  parameter_group_name   = aws_db_parameter_group.postgres_logical_cdc.name
  publicly_accessible    = false

  backup_retention_period = 14
  copy_tags_to_snapshot   = true
  deletion_protection     = true
  skip_final_snapshot     = false
  final_snapshot_identifier = "kenzup-${var.environment}-payments-final"

  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]
  auto_minor_version_upgrade      = true
}