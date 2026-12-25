data "aws_availability_zones" "available" {
  state = "available"
}

resource "aws_vpc" "kenzup" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "kenzup-${var.environment}-vpc" }
}

resource "aws_subnet" "private" {
  count             = 3
  vpc_id            = aws_vpc.kenzup.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 4, count.index)
  availability_zone = data.aws_availability_zones.available.names[count.index]

  tags = { Name = "kenzup-${var.environment}-private-${count.index + 1}" }
}

resource "aws_kms_key" "kenzup" {
  description             = "KMS key for kenzup SQS, RDS, Redshift, and DMS"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}

resource "aws_kms_alias" "kenzup" {
  name          = "alias/kenzup-${var.environment}"
  target_key_id = aws_kms_key.kenzup.key_id
}

resource "aws_security_group" "rds" {
  name        = "kenzup-${var.environment}-rds-sg"
  description = "PostgreSQL access from EKS workers and DMS"
  vpc_id      = aws_vpc.kenzup.id

  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [var.eks_node_security_group_id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "redshift" {
  name        = "kenzup-${var.environment}-redshift-sg"
  description = "Redshift Serverless access from VPC/DMS/BI"
  vpc_id      = aws_vpc.kenzup.id

  ingress {
    from_port   = 5439
    to_port     = 5439
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "dms" {
  name        = "kenzup-${var.environment}-dms-sg"
  description = "DMS replication instance security group"
  vpc_id      = aws_vpc.kenzup.id

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group_rule" "rds_from_dms" {
  type                     = "ingress"
  from_port                = 5432
  to_port                  = 5432
  protocol                 = "tcp"
  source_security_group_id = aws_security_group.dms.id
  security_group_id        = aws_security_group.rds.id
}

resource "aws_security_group_rule" "redshift_from_dms" {
  type                     = "ingress"
  from_port                = 5439
  to_port                  = 5439
  protocol                 = "tcp"
  source_security_group_id = aws_security_group.dms.id
  security_group_id        = aws_security_group.redshift.id
}