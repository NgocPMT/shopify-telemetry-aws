# CI/CD Workflows

GitHub Actions automates linting, typechecking, builds, tests, security checks, and manual-approval production deployments for each component.

## CI Workflows

| Workflow | Trigger Paths | Stages |
|---|---|---|
| [`frontend-ci.yml`](frontend-ci.yml) | `frontend/**` | Lint/format, typecheck, build, unit & integration tests, SAST, DAST |
| [`backend-ci.yml`](backend-ci.yml) | `backend/**`, `db/migrations/**`, `k8s/**` | Lint/format, typecheck, build, unit & integration tests (with PostgreSQL), SAST, DAST |
| [`workers-ci.yml`](workers-ci.yml) | `workers/**` | Ruff lint/format, pytest |

## CD Setup

Merges to `main` that pass each component's CI workflow automatically build the release artifact and pause at a protected GitHub Environment until a reviewer approves deployment.

### 1. Provision AWS Deploy Credentials

Apply the Terraform stack in [`infra/`](../../infra) and inspect the outputs:

```bash
cd infra
terraform apply
terraform output
```

In AWS IAM, generate access keys for the three CD deploy users reported by:
- `frontend_cd_iam_user_name`
- `backend_cd_iam_user_name`
- `workers_cd_iam_user_name`

### 2. Configure GitHub Environments

For each environment below (`Settings → Environments → New environment`), set:
- **Required reviewers:** At least 1 reviewer
- **Deployment branches and tags:** `Selected branches and tags` → `main`
- **Secrets:** `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`

#### `frontend-production` ([`frontend-cd.yml`](frontend-cd.yml))
Syncs the Vite build to S3 and invalidates CloudFront.

- **Variables:**
  - `AWS_REGION` (e.g., `ap-southeast-2`)
  - `S3_BUCKET` (`terraform output -raw frontend_bucket_name`)
  - `CLOUDFRONT_DIST_ID` (`terraform output -raw cloudfront_distribution_id`)
  - `DOMAIN_NAME` (optional, defaults to `emercard.id.vn`)

#### `backend-production` ([`backend-cd.yml`](backend-cd.yml))
Builds the `linux/arm64` image, pushes to ECR, and rolls out to K3s via AWS SSM.

- **Variables:**
  - `AWS_REGION` (e.g., `ap-southeast-2`)
  - `ECR_REPO` (`terraform output -raw ecr_repository_name`)
  - `EC2_INSTANCE_ID` (`terraform output -raw backend_ec2_instance_id`)
  - `DOMAIN_NAME` (optional, defaults to `emercard.id.vn`)

#### `workers-production` ([`workers-cd.yml`](workers-cd.yml))
Packages the ARM64 Lambda zip and `linux/arm64` reconciliation image, then updates AWS Lambda and the K3s CronJob via AWS SSM.

- **Variables:**
  - `AWS_REGION` (e.g., `ap-southeast-2`)
  - `LAMBDA_FUNCTION_NAME` (`terraform output -raw webhook_worker_lambda_name`)
  - `RECONCILIATION_ECR_REPO` (`terraform output -raw reconciliation_worker_ecr_repository_name`)
  - `EC2_INSTANCE_ID` (`terraform output -raw backend_ec2_instance_id`)
