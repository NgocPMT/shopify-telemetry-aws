data "aws_ec2_managed_prefix_list" "cloudfront" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

# --- Security Group ---

resource "aws_security_group" "backend" {
  name        = "${var.project_name}-backend-sg"
  description = "Allow HTTP/HTTPS traffic"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "cloudfront_http" {
  security_group_id = aws_security_group.backend.id
  description       = "CloudFront same-site requests"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront.id
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.backend.id
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

# --- IAM Role & Instance Profile ---

data "aws_iam_policy_document" "ec2_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ec2_backend" {
  name               = "${var.project_name}-ec2-role"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume_role.json
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.ec2_backend.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy_attachment" "ecr_pull" {
  role       = aws_iam_role.ec2_backend.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryPullOnly"
}

resource "aws_iam_role_policy_attachment" "cloudwatch_agent" {
  role       = aws_iam_role.ec2_backend.name
  policy_arn = "arn:aws:iam::aws:policy/CloudWatchAgentServerPolicy"
}

data "aws_iam_policy_document" "ec2_webhook_ingest" {
  statement {
    sid    = "AllowWebhookRawEventsAndQueue"
    effect = "Allow"
    actions = [
      "s3:PutObject",
      "s3:GetObject",
      "sqs:SendMessage",
      "sqs:GetQueueAttributes",
    ]
    resources = [
      aws_sqs_queue.webhooks.arn,
      "${aws_s3_bucket.webhook_raw_events.arn}/*",
    ]
  }

  statement {
    sid       = "AllowWebhookDLQInspect"
    effect    = "Allow"
    actions   = ["sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.webhook_dlq.arn]
  }
}

resource "aws_iam_role_policy" "ec2_webhook_ingest" {
  name   = "${var.project_name}-backend-webhook-ingest"
  role   = aws_iam_role.ec2_backend.name
  policy = data.aws_iam_policy_document.ec2_webhook_ingest.json
}

resource "aws_iam_instance_profile" "ec2_backend" {
  name = "${var.project_name}-ec2-role"
  role = aws_iam_role.ec2_backend.name
}

# --- EC2 Instance & Elastic IP ---

resource "aws_key_pair" "backend" {
  count = var.backend_ssh_public_key != null ? 1 : 0

  key_name   = "${var.project_name}-backend"
  public_key = var.backend_ssh_public_key
}

resource "aws_instance" "backend" {
  ami                    = var.backend_ami_id
  instance_type          = var.backend_instance_type
  subnet_id              = aws_subnet.public["a"].id
  vpc_security_group_ids = [aws_security_group.backend.id]
  iam_instance_profile   = aws_iam_instance_profile.ec2_backend.name
  key_name               = var.backend_ssh_public_key != null ? aws_key_pair.backend[0].key_name : null

  user_data = <<-EOF
    #!/usr/bin/env bash
    set -euo pipefail
    curl -sfL https://get.k3s.io | sh -
    chmod 644 /etc/rancher/k3s/k3s.yaml

    export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
    until kubectl get namespace default >/dev/null 2>&1; do
      sleep 2
    done

    kubectl apply -f - <<'SECRET_EOF'
    apiVersion: v1
    kind: Secret
    metadata:
      name: backend-secrets
      namespace: default
    type: Opaque
    data:
      DATABASE_URL: ${base64encode("postgresql://${urlencode(var.rds_username)}:${urlencode(var.rds_password)}@${aws_db_instance.main.endpoint}/${var.rds_db_name}?sslmode=verify-full")}
      SHOPIFY_SHOP_DOMAIN: ${base64encode(var.shopify_shop_domain)}
      SHOPIFY_CLIENT_ID: ${base64encode(var.shopify_client_id)}
      SHOPIFY_CLIENT_SECRET: ${base64encode(var.shopify_client_secret)}
      SHOPIFY_API_VERSION: ${base64encode(var.shopify_api_version)}
      SYNC_SECRET: ${base64encode(var.sync_secret)}
    SECRET_EOF

    curl -fsSL -o /tmp/amazon-cloudwatch-agent.deb \
      https://amazoncloudwatch-agent.s3.amazonaws.com/ubuntu/arm64/latest/amazon-cloudwatch-agent.deb
    dpkg -i -E /tmp/amazon-cloudwatch-agent.deb
    rm -f /tmp/amazon-cloudwatch-agent.deb
    echo '${base64encode(file("${path.module}/cloudwatch-agent-config.json"))}' | base64 -d \
      > /opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json
    /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl \
      -a fetch-config -m ec2 -s -c file:/opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json
  EOF

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  root_block_device {
    volume_size = var.backend_root_volume_size
    volume_type = "gp3"
  }

  tags = {
    Name = "${var.project_name}-backend"
  }

  lifecycle {
    ignore_changes = [ami, user_data, key_name]
  }
}

resource "aws_eip" "backend" {
  domain = "vpc"
}

resource "aws_eip_association" "backend" {
  instance_id   = aws_instance.backend.id
  allocation_id = aws_eip.backend.id
}
