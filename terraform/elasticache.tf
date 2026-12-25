resource "aws_security_group" "redis" {
  name        = "kenzup-${var.environment}-redis-sg"
  description = "ElastiCache access from EKS api and worker pods"
  vpc_id      = aws_vpc.kenzup.id

  ingress {
    from_port       = 6379
    to_port         = 6379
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

resource "aws_elasticache_subnet_group" "kenzup" {
  name       = "kenzup-${var.environment}-redis-subnets"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_elasticache_replication_group" "kenzup" {
  replication_group_id       = "kenzup-${var.environment}-cache"
  description                = "HA Valkey (Redis-compatible) cache for kenzup"
  engine                     = "valkey" # or "redis"
  engine_version             = "8.0"
  node_type                  = "cache.r7g.large"
  num_cache_clusters         = 2
  port                       = 6379

  subnet_group_name          = aws_elasticache_subnet_group.kenzup.name
  security_group_ids         = [aws_security_group.redis.id]

  multi_az_enabled           = true
  automatic_failover_enabled = true

  at_rest_encryption_enabled = true
  kms_key_id                 = aws_kms_key.kenzup.arn
  transit_encryption_enabled = true
  auth_token                 = var.redis_auth_token

  snapshot_retention_limit   = 7
}

output "elasticache_primary_endpoint" {
  value = aws_elasticache_replication_group.kenzup.primary_endpoint_address
}

output "elasticache_reader_endpoint" {
  value = aws_elasticache_replication_group.kenzup.reader_endpoint_address
}