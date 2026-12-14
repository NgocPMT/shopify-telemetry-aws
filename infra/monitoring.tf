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
