# --- SNS Alert Topics (Regional + us-east-1 for CloudFront/Route 53) ---

resource "aws_sns_topic" "alerts" {
  name = "${var.project_name}-alerts"
}

resource "aws_sns_topic" "alerts_us_east_1" {
  provider = aws.us_east_1
  name     = "${var.project_name}-alerts-us-east-1"
}

resource "aws_sns_topic_subscription" "alerts_email" {
  count = var.alert_email != null ? 1 : 0

  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_sns_topic_subscription" "alerts_email_us_east_1" {
  provider = aws.us_east_1
  count    = var.alert_email != null ? 1 : 0

  topic_arn = aws_sns_topic.alerts_us_east_1.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# --- K3s Container Log Group ---

resource "aws_cloudwatch_log_group" "k3s_containers" {
  name              = "/aws/k3s/${var.project_name}/containers"
  retention_in_days = 30
}

# --- Route 53 External Health Check (/api/ready) ---

resource "aws_route53_health_check" "api_ready" {
  fqdn              = var.domain_name
  port              = 443
  type              = "HTTPS"
  resource_path     = "/api/ready"
  failure_threshold = 3
  request_interval  = 30
  enable_sni        = true
  measure_latency   = true

  tags = {
    Name = "${var.project_name}-api-ready"
  }
}

# --- SQS & DLQ Alarms (ap-southeast-2) ---

resource "aws_cloudwatch_metric_alarm" "webhook_dlq_messages" {
  alarm_name          = "${var.project_name}-webhook-dlq-messages"
  alarm_description   = "Triggers when one or more webhook messages land in the dead-letter queue"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  period              = 60
  statistic           = "Maximum"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = aws_sqs_queue.webhook_dlq.name
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "webhook_queue_oldest_message" {
  alarm_name          = "${var.project_name}-webhook-queue-age"
  alarm_description   = "Triggers when oldest queued webhook message exceeds 5 minutes"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateAgeOfOldestMessage"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 3
  period              = 60
  statistic           = "Maximum"
  threshold           = 300
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = aws_sqs_queue.webhooks.name
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

# --- Lambda Webhook Worker Alarms (ap-southeast-2) ---

resource "aws_cloudwatch_metric_alarm" "lambda_webhook_errors" {
  alarm_name          = "${var.project_name}-lambda-webhook-errors"
  alarm_description   = "Triggers when the webhook worker Lambda reports invocation errors"
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  period              = 60
  statistic           = "Sum"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.webhook_worker.function_name
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "lambda_webhook_throttles" {
  alarm_name          = "${var.project_name}-lambda-webhook-throttles"
  alarm_description   = "Triggers when the webhook worker Lambda is throttled"
  namespace           = "AWS/Lambda"
  metric_name         = "Throttles"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  period              = 60
  statistic           = "Sum"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.webhook_worker.function_name
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "lambda_webhook_duration" {
  alarm_name          = "${var.project_name}-lambda-webhook-duration"
  alarm_description   = "Triggers when webhook worker Lambda duration approaches the 30s timeout"
  namespace           = "AWS/Lambda"
  metric_name         = "Duration"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 3
  period              = 60
  statistic           = "Maximum"
  threshold           = 25000
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.webhook_worker.function_name
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

# --- RDS PostgreSQL Alarms (ap-southeast-2) ---

resource "aws_cloudwatch_metric_alarm" "rds_cpu" {
  alarm_name          = "${var.project_name}-rds-high-cpu"
  alarm_description   = "Triggers when RDS CPU utilization exceeds 80%"
  namespace           = "AWS/RDS"
  metric_name         = "CPUUtilization"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  period              = 300
  statistic           = "Average"
  threshold           = 80
  treat_missing_data  = "missing"

  dimensions = {
    DBInstanceIdentifier = aws_db_instance.main.identifier
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "rds_freeable_memory" {
  alarm_name          = "${var.project_name}-rds-low-memory"
  alarm_description   = "Triggers when RDS freeable memory drops below 128 MiB"
  namespace           = "AWS/RDS"
  metric_name         = "FreeableMemory"
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 2
  period              = 300
  statistic           = "Average"
  threshold           = 134217728
  treat_missing_data  = "missing"

  dimensions = {
    DBInstanceIdentifier = aws_db_instance.main.identifier
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "rds_free_storage" {
  alarm_name          = "${var.project_name}-rds-low-storage"
  alarm_description   = "Triggers when RDS free storage space drops below 2 GiB"
  namespace           = "AWS/RDS"
  metric_name         = "FreeStorageSpace"
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 2
  period              = 300
  statistic           = "Average"
  threshold           = 2147483648
  treat_missing_data  = "missing"

  dimensions = {
    DBInstanceIdentifier = aws_db_instance.main.identifier
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "rds_connections" {
  alarm_name          = "${var.project_name}-rds-high-connections"
  alarm_description   = "Triggers when RDS database connections exceed 60"
  namespace           = "AWS/RDS"
  metric_name         = "DatabaseConnections"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  period              = 300
  statistic           = "Maximum"
  threshold           = 60
  treat_missing_data  = "missing"

  dimensions = {
    DBInstanceIdentifier = aws_db_instance.main.identifier
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

# --- EC2 Backend & CloudWatch Agent Alarms (ap-southeast-2) ---

resource "aws_cloudwatch_metric_alarm" "ec2_status_check" {
  alarm_name          = "${var.project_name}-ec2-status-check-failed"
  alarm_description   = "Triggers when the backend K3s EC2 instance fails system or instance status checks"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  period              = 60
  statistic           = "Maximum"
  threshold           = 0
  treat_missing_data  = "breaching"

  dimensions = {
    InstanceId = aws_instance.backend.id
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "ec2_cpu" {
  alarm_name          = "${var.project_name}-ec2-high-cpu"
  alarm_description   = "Triggers when backend EC2 CPU utilization exceeds 80%"
  namespace           = "AWS/EC2"
  metric_name         = "CPUUtilization"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  period              = 300
  statistic           = "Average"
  threshold           = 80
  treat_missing_data  = "missing"

  dimensions = {
    InstanceId = aws_instance.backend.id
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "ec2_memory" {
  alarm_name          = "${var.project_name}-ec2-high-memory"
  alarm_description   = "Triggers when backend EC2 memory usage exceeds 85% or CWAgent stops reporting"
  namespace           = "CWAgent"
  metric_name         = "mem_used_percent"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  period              = 300
  statistic           = "Average"
  threshold           = 85
  treat_missing_data  = "breaching"

  dimensions = {
    InstanceId = aws_instance.backend.id
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "ec2_disk" {
  alarm_name          = "${var.project_name}-ec2-high-disk"
  alarm_description   = "Triggers when backend EC2 root disk usage exceeds 85% or CWAgent stops reporting"
  namespace           = "CWAgent"
  metric_name         = "disk_used_percent"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  period              = 300
  statistic           = "Average"
  threshold           = 85
  treat_missing_data  = "breaching"

  dimensions = {
    InstanceId = aws_instance.backend.id
  }

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

# --- K3s Reconciliation Log Metric Filters & Alarms (ap-southeast-2) ---

resource "aws_cloudwatch_log_metric_filter" "reconciliation_failure" {
  name           = "${var.project_name}-reconciliation-failures"
  log_group_name = aws_cloudwatch_log_group.k3s_containers.name
  pattern        = "{ $.kubernetes.container_name = \"reconciliation-worker\" && $.message = \"*Nightly reconciliation aborted*\" }"

  metric_transformation {
    name          = "ReconciliationFailures"
    namespace     = "${var.project_name}/Workers"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_metric_alarm" "reconciliation_failure" {
  alarm_name          = "${var.project_name}-reconciliation-failure"
  alarm_description   = "Triggers when the nightly reconciliation CronJob logs an aborted run"
  namespace           = "${var.project_name}/Workers"
  metric_name         = aws_cloudwatch_log_metric_filter.reconciliation_failure.metric_transformation[0].name
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  period              = 300
  statistic           = "Sum"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_log_metric_filter" "reconciliation_success" {
  name           = "${var.project_name}-reconciliation-successes"
  log_group_name = aws_cloudwatch_log_group.k3s_containers.name
  pattern        = "{ $.kubernetes.container_name = \"reconciliation-worker\" && $.report_date = \"*\" }"

  metric_transformation {
    name      = "ReconciliationSuccesses"
    namespace = "${var.project_name}/Workers"
    value     = "1"
  }
}

resource "aws_cloudwatch_metric_alarm" "reconciliation_heartbeat" {
  alarm_name          = "${var.project_name}-reconciliation-missed"
  alarm_description   = "Triggers if no successful nightly reconciliation summary is logged within 24 hours"
  namespace           = "${var.project_name}/Workers"
  metric_name         = aws_cloudwatch_log_metric_filter.reconciliation_success.metric_transformation[0].name
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 1
  period              = 86400
  statistic           = "Sum"
  threshold           = 1
  treat_missing_data  = "breaching"

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
}

# --- CloudFront & Route 53 Alarms (us-east-1) ---

resource "aws_cloudwatch_metric_alarm" "cloudfront_5xx" {
  provider = aws.us_east_1

  alarm_name          = "${var.project_name}-cloudfront-5xx"
  alarm_description   = "Triggers when CloudFront 5xx error rate exceeds 1%"
  namespace           = "AWS/CloudFront"
  metric_name         = "5xxErrorRate"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  period              = 300
  statistic           = "Average"
  threshold           = 1
  treat_missing_data  = "notBreaching"

  dimensions = {
    DistributionId = aws_cloudfront_distribution.frontend.id
    Region         = "Global"
  }

  alarm_actions = [aws_sns_topic.alerts_us_east_1.arn]
  ok_actions    = [aws_sns_topic.alerts_us_east_1.arn]
}

resource "aws_cloudwatch_metric_alarm" "cloudfront_4xx" {
  provider = aws.us_east_1

  alarm_name          = "${var.project_name}-cloudfront-4xx"
  alarm_description   = "Triggers when CloudFront 4xx error rate exceeds 15%"
  namespace           = "AWS/CloudFront"
  metric_name         = "4xxErrorRate"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  period              = 300
  statistic           = "Average"
  threshold           = 15
  treat_missing_data  = "notBreaching"

  dimensions = {
    DistributionId = aws_cloudfront_distribution.frontend.id
    Region         = "Global"
  }

  alarm_actions = [aws_sns_topic.alerts_us_east_1.arn]
  ok_actions    = [aws_sns_topic.alerts_us_east_1.arn]
}

resource "aws_cloudwatch_metric_alarm" "api_ready_health" {
  provider = aws.us_east_1

  alarm_name          = "${var.project_name}-api-ready-down"
  alarm_description   = "Triggers when Route 53 external health check for /api/ready fails"
  namespace           = "AWS/Route53"
  metric_name         = "HealthCheckStatus"
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 2
  period              = 60
  statistic           = "Minimum"
  threshold           = 1
  treat_missing_data  = "breaching"

  dimensions = {
    HealthCheckId = aws_route53_health_check.api_ready.id
  }

  alarm_actions = [aws_sns_topic.alerts_us_east_1.arn]
  ok_actions    = [aws_sns_topic.alerts_us_east_1.arn]
}

# --- Unified CloudWatch Dashboard ---

resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = "${var.project_name}-overview"

  dashboard_body = jsonencode({
    widgets = [
      {
        type   = "metric"
        x      = 0
        y      = 0
        width  = 12
        height = 6
        properties = {
          title   = "CloudFront Requests & Error Rates"
          region  = "us-east-1"
          stat    = "Average"
          period  = 300
          view    = "timeSeries"
          stacked = false
          metrics = [
            ["AWS/CloudFront", "Requests", "DistributionId", aws_cloudfront_distribution.frontend.id, "Region", "Global", { stat = "Sum", yAxis = "left" }],
            [".", "5xxErrorRate", ".", ".", ".", ".", { yAxis = "right" }],
            [".", "4xxErrorRate", ".", ".", ".", ".", { yAxis = "right" }]
          ]
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 0
        width  = 12
        height = 6
        properties = {
          title   = "Route 53 /api/ready Health & Latency"
          region  = "us-east-1"
          period  = 60
          view    = "timeSeries"
          stacked = false
          metrics = [
            ["AWS/Route53", "HealthCheckStatus", "HealthCheckId", aws_route53_health_check.api_ready.id, { stat = "Minimum", yAxis = "left" }],
            [".", "ConnectionTime", ".", ".", { stat = "Average", yAxis = "right" }],
            [".", "TimeToFirstByte", ".", ".", { stat = "Average", yAxis = "right" }]
          ]
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 6
        width  = 12
        height = 6
        properties = {
          title   = "EC2 Backend CPU & Status Check"
          region  = var.aws_region
          period  = 300
          view    = "timeSeries"
          stacked = false
          metrics = [
            ["AWS/EC2", "CPUUtilization", "InstanceId", aws_instance.backend.id, { stat = "Average", yAxis = "left" }],
            [".", "StatusCheckFailed", ".", ".", { stat = "Maximum", yAxis = "right" }]
          ]
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 6
        width  = 12
        height = 6
        properties = {
          title   = "EC2 Backend Memory & Root Disk (CWAgent)"
          region  = var.aws_region
          period  = 300
          view    = "timeSeries"
          stacked = false
          metrics = [
            ["CWAgent", "mem_used_percent", "InstanceId", aws_instance.backend.id, { stat = "Average" }],
            [".", "disk_used_percent", ".", ".", { stat = "Average" }]
          ]
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 12
        width  = 12
        height = 6
        properties = {
          title   = "SQS Webhooks & DLQ"
          region  = var.aws_region
          period  = 60
          view    = "timeSeries"
          stacked = false
          metrics = [
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", aws_sqs_queue.webhooks.name, { stat = "Maximum", yAxis = "left" }],
            [".", "ApproximateNumberOfMessagesVisible", ".", aws_sqs_queue.webhook_dlq.name, { stat = "Maximum", yAxis = "left" }],
            [".", "ApproximateAgeOfOldestMessage", ".", aws_sqs_queue.webhooks.name, { stat = "Maximum", yAxis = "right" }]
          ]
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 12
        width  = 12
        height = 6
        properties = {
          title   = "Lambda Webhook Worker"
          region  = var.aws_region
          period  = 60
          view    = "timeSeries"
          stacked = false
          metrics = [
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.webhook_worker.function_name, { stat = "Sum", yAxis = "left" }],
            [".", "Errors", ".", ".", { stat = "Sum", yAxis = "left" }],
            [".", "Throttles", ".", ".", { stat = "Sum", yAxis = "left" }],
            [".", "Duration", ".", ".", { stat = "Average", yAxis = "right" }]
          ]
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 18
        width  = 8
        height = 6
        properties = {
          title   = "RDS CPU & Connections"
          region  = var.aws_region
          period  = 300
          view    = "timeSeries"
          stacked = false
          metrics = [
            ["AWS/RDS", "CPUUtilization", "DBInstanceIdentifier", aws_db_instance.main.identifier, { stat = "Average", yAxis = "left" }],
            [".", "DatabaseConnections", ".", ".", { stat = "Maximum", yAxis = "right" }]
          ]
        }
      },
      {
        type   = "metric"
        x      = 8
        y      = 18
        width  = 8
        height = 6
        properties = {
          title   = "RDS Memory & Free Storage"
          region  = var.aws_region
          period  = 300
          view    = "timeSeries"
          stacked = false
          metrics = [
            ["AWS/RDS", "FreeableMemory", "DBInstanceIdentifier", aws_db_instance.main.identifier, { stat = "Average", yAxis = "left" }],
            [".", "FreeStorageSpace", ".", ".", { stat = "Average", yAxis = "right" }]
          ]
        }
      },
      {
        type   = "metric"
        x      = 16
        y      = 18
        width  = 8
        height = 6
        properties = {
          title   = "Nightly Reconciliation CronJob"
          region  = var.aws_region
          period  = 86400
          view    = "timeSeries"
          stacked = false
          metrics = [
            ["${var.project_name}/Workers", "ReconciliationSuccesses", { stat = "Sum" }],
            [".", "ReconciliationFailures", { stat = "Sum" }]
          ]
        }
      }
    ]
  })
}
