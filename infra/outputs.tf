output "frontend_bucket_name" {
  description = "S3 bucket name hosting the frontend static build"
  value       = aws_s3_bucket.frontend.id
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution ID serving the frontend and API"
  value       = aws_cloudfront_distribution.frontend.id
}

output "frontend_cd_iam_user_name" {
  description = "IAM user name for GitHub Actions frontend CD deployments"
  value       = aws_iam_user.frontend_cd.name
}

output "backend_cd_iam_user_name" {
  description = "IAM user name for GitHub Actions backend CD deployments"
  value       = aws_iam_user.backend_cd.name
}

output "ecr_repository_name" {
  description = "ECR repository name for the backend container image"
  value       = aws_ecr_repository.backend.name
}

output "backend_ec2_instance_id" {
  description = "EC2 instance ID running the backend K3s node"
  value       = aws_instance.backend.id
}

output "webhook_raw_events_bucket_name" {
  description = "S3 bucket name storing raw Shopify webhook payloads"
  value       = aws_s3_bucket.webhook_raw_events.bucket
}

output "webhook_sqs_queue_url" {
  description = "Primary SQS queue URL for Shopify webhook processing"
  value       = aws_sqs_queue.webhooks.url
}

output "webhook_sqs_dlq_url" {
  description = "Dead-letter SQS queue URL for failed webhook deliveries"
  value       = aws_sqs_queue.webhook_dlq.url
}

output "webhook_worker_lambda_name" {
  description = "Lambda function name processing queued Shopify webhook events"
  value       = aws_lambda_function.webhook_worker.function_name
}

output "workers_cd_iam_user_name" {
  description = "IAM user name for GitHub Actions workers CD deployments"
  value       = aws_iam_user.workers_cd.name
}

output "reconciliation_worker_ecr_repository_name" {
  description = "ECR repository name for the nightly reconciliation worker image"
  value       = aws_ecr_repository.reconciliation_worker.name
}

output "alerts_sns_topic_arn" {
  description = "SNS topic ARN for regional CloudWatch alarms"
  value       = aws_sns_topic.alerts.arn
}

output "alerts_us_east_1_sns_topic_arn" {
  description = "SNS topic ARN for us-east-1 CloudFront and Route 53 alarms"
  value       = aws_sns_topic.alerts_us_east_1.arn
}

output "k3s_containers_log_group_name" {
  description = "CloudWatch Log Group name for K3s container logs"
  value       = aws_cloudwatch_log_group.k3s_containers.name
}

output "route53_health_check_id" {
  description = "Route 53 health check ID monitoring /api/ready"
  value       = aws_route53_health_check.api_ready.id
}
