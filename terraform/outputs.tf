output "sqs_payments_queue_url" {
  value = aws_sqs_queue.payments.url
}

output "sqs_payment_dlq_url" {
  value = aws_sqs_queue.payment_dlq.url
}

output "rds_payments_endpoint" {
  value = aws_db_instance.payments.address
}

output "redshift_workgroup_endpoint" {
  value = aws_redshiftserverless_workgroup.kenzup.endpoint
}

output "dms_replication_task_arn" {
  value = aws_dms_replication_task.payments_cdc.replication_task_arn
}