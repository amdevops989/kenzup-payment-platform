data "aws_iam_policy_document" "dms_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["dms.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "dms_vpc_role" {
  name               = "dms-vpc-role"
  assume_role_policy = data.aws_iam_policy_document.dms_assume_role.json
}

resource "aws_iam_role_policy_attachment" "dms_vpc_role" {
  role       = aws_iam_role.dms_vpc_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonDMSVPCManagementRole"
}

resource "aws_iam_role" "dms_cloudwatch_logs_role" {
  name               = "dms-cloudwatch-logs-role"
  assume_role_policy = data.aws_iam_policy_document.dms_assume_role.json
}

resource "aws_iam_role_policy_attachment" "dms_cloudwatch_logs_role" {
  role       = aws_iam_role.dms_cloudwatch_logs_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonDMSCloudWatchLogsRole"
}

resource "aws_dms_replication_subnet_group" "kenzup" {
  replication_subnet_group_id          = "kenzup-${var.environment}-dms-subnets"
  replication_subnet_group_description = "Private subnets for kenzup DMS"
  subnet_ids                           = aws_subnet.private[*].id
}

resource "aws_dms_replication_instance" "kenzup" {
  replication_instance_id     = "kenzup-${var.environment}-dms"
  replication_instance_class  = var.dms_replication_instance_class
  allocated_storage           = 100
  multi_az                    = true
  publicly_accessible         = false
  replication_subnet_group_id = aws_dms_replication_subnet_group.kenzup.replication_subnet_group_id
  vpc_security_group_ids      = [aws_security_group.dms.id]
  kms_key_arn                 = aws_kms_key.kenzup.arn
  apply_immediately           = false

  depends_on = [
    aws_iam_role_policy_attachment.dms_vpc_role,
    aws_iam_role_policy_attachment.dms_cloudwatch_logs_role
  ]
}

resource "aws_dms_endpoint" "rds_source" {
  endpoint_id   = "kenzup-${var.environment}-pg-src"
  endpoint_type = "source"
  engine_name   = "postgres"
  server_name   = aws_db_instance.payments.address
  port          = 5432
  database_name = var.db_name
  username      = var.db_username
  # Supply password via TF_VAR_rds_password or AWS Secrets Manager in CI/CD
  password = var.rds_password
  ssl_mode = "require"
}

resource "aws_dms_endpoint" "redshift_target" {
  endpoint_id   = "kenzup-${var.environment}-rs-tgt"
  endpoint_type = "target"
  engine_name   = "redshift"
  server_name   = aws_redshiftserverless_workgroup.kenzup.endpoint[0].address
  port          = 5439
  database_name = "kenzup_dw"
  username      = var.redshift_admin_username
  password      = random_password.redshift_admin.result
  ssl_mode      = "require"
}

resource "aws_dms_replication_task" "payments_cdc" {
  replication_task_id       = "kenzup-${var.environment}-payments-cdc"
  migration_type            = "full-load-and-cdc"
  replication_instance_arn  = aws_dms_replication_instance.kenzup.replication_instance_arn
  source_endpoint_arn       = aws_dms_endpoint.rds_source.endpoint_arn
  target_endpoint_arn       = aws_dms_endpoint.redshift_target.endpoint_arn
  table_mappings = jsonencode({
    rules = [
      {
        rule-type = "selection"
        rule-id   = "1"
        rule-name = "include-public-payments"
        object-locator = {
          schema-name = "public"
          table-name  = "%"
        }
        rule-action = "include"
      }
    ]
  })
}