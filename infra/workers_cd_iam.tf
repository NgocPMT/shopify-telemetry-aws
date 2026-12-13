resource "aws_iam_user" "workers_cd" {
  name = "${var.project_name}-workers-cd"

  tags = {
    Name = "${var.project_name}-workers-cd"
  }
}

data "aws_iam_policy_document" "workers_cd" {
  statement {
    sid    = "AllowDeployWebhookWorkerLambda"
    effect = "Allow"
    actions = [
      "lambda:GetFunction",
      "lambda:GetFunctionConfiguration",
      "lambda:UpdateFunctionCode",
      "lambda:UpdateFunctionConfiguration",
    ]
    resources = [aws_lambda_function.webhook_worker.arn]
  }

  statement {
    sid       = "AllowECRAuth"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid    = "AllowECRPushReconciliationImage"
    effect = "Allow"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:CompleteLayerUpload",
      "ecr:DescribeImages",
      "ecr:InitiateLayerUpload",
      "ecr:PutImage",
      "ecr:UploadLayerPart",
    ]
    resources = [aws_ecr_repository.reconciliation_worker.arn]
  }

  statement {
    sid       = "AllowDescribeBackendEC2"
    effect    = "Allow"
    actions   = ["ec2:DescribeInstances"]
    resources = ["*"]
  }

  statement {
    sid     = "AllowSSMSendCommandToBackend"
    effect  = "Allow"
    actions = ["ssm:SendCommand"]
    resources = [
      aws_instance.backend.arn,
      "arn:aws:ssm:${var.aws_region}::document/AWS-RunShellScript",
    ]
  }

  statement {
    sid       = "AllowSSMGetCommandInvocation"
    effect    = "Allow"
    actions   = ["ssm:GetCommandInvocation"]
    resources = ["*"]
  }
}

resource "aws_iam_user_policy" "workers_cd" {
  name   = "${var.project_name}-workers-cd-deploy"
  user   = aws_iam_user.workers_cd.name
  policy = data.aws_iam_policy_document.workers_cd.json
}
