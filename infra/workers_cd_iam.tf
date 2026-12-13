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
}

resource "aws_iam_user_policy" "workers_cd" {
  name   = "${var.project_name}-workers-cd-deploy"
  user   = aws_iam_user.workers_cd.name
  policy = data.aws_iam_policy_document.workers_cd.json
}
