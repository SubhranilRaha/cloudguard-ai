output "schedule_name" {
  value = aws_scheduler_schedule.this.name
}

output "dlq_url" {
  description = "Check this queue if a scheduled run failed"
  value       = aws_sqs_queue.dlq.url
}

output "dlq_arn" {
  value = aws_sqs_queue.dlq.arn
}