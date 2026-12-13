resource "aws_ecr_repository" "backend" {
  name                 = "${var.project_name}-backend"
  image_tag_mutability = "IMMUTABLE"
}

resource "aws_ecr_repository" "reconciliation_worker" {
  name                 = "${var.project_name}-reconciliation-worker"
  image_tag_mutability = "IMMUTABLE"
}
