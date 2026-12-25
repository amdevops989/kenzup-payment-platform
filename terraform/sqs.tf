resource "aws_sqs_queue" "payment_dlq" {
  name                        = "kenzup-${var.environment}-payment-dlq.fifo"
  fifo_queue                  = true
  content_based_deduplication = false
  message_retention_seconds     = 1209600 # 14 days
  kms_master_key_id           = aws_kms_key.kenzup.key_id
  kms_data_key_reuse_period_seconds = 300
}

resource "aws_sqs_queue" "payments" {
  name                        = "kenzup-${var.environment}-payments.fifo"
  fifo_queue                  = true
  content_based_deduplication = false
  visibility_timeout_seconds    = 120 # > worst-case worker payment tx time
  message_retention_seconds     = 345600
  receive_wait_time_seconds     = 20
  kms_master_key_id           = aws_kms_key.kenzup.key_id
  kms_data_key_reuse_period_seconds = 300
}

resource "aws_sqs_queue_redrive_policy" "payments" {
  queue_url = aws_sqs_queue.payments.id
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.payment_dlq.arn
    maxReceiveCount     = 5
  })
}