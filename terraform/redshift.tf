resource "random_password" "redshift_admin" {
  length  = 24
  special = false
}

resource "aws_secretsmanager_secret" "redshift_admin" {
  name       = "kenzup/${var.environment}/redshift-admin"
  kms_key_id = aws_kms_key.kenzup.arn
}

resource "aws_secretsmanager_secret_version" "redshift_admin" {
  secret_id = aws_secretsmanager_secret.redshift_admin.id
  secret_string = jsonencode({
    username = var.redshift_admin_username
    password = random_password.redshift_admin.result
  })
}

resource "aws_redshiftserverless_namespace" "kenzup" {
  namespace_name      = "kenzup-${var.environment}-ns"
  db_name             = "kenzup_dw"
  admin_username      = var.redshift_admin_username
  admin_user_password = random_password.redshift_admin.result
  kms_key_id          = aws_kms_key.kenzup.arn
}

resource "aws_redshiftserverless_workgroup" "kenzup" {
  namespace_name      = aws_redshiftserverless_namespace.kenzup.namespace_name
  workgroup_name      = "kenzup-${var.environment}-wg"
  base_capacity       = var.redshift_base_capacity_rpu
  max_capacity        = var.redshift_max_capacity_rpu
  enhanced_vpc_routing = true
  publicly_accessible = false
  subnet_ids          = aws_subnet.private[*].id
  security_group_ids  = [aws_security_group.redshift.id]
}