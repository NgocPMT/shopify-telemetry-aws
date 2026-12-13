# Shopify Order & Inventory Telemetry

A single-tenant Shopify app that collects store orders, refunds, and inventory updates in real time, stores the data safely, and displays sales and stock metrics on a web dashboard.

## Planned Features

* **Real-time Order & Inventory Collection:** Receives order, refund, and stock updates from Shopify, verifies request signatures, and queues them so traffic spikes do not drop data.

* **Data Storage & Backup:** Saves raw copies of every incoming event to cloud storage and updates clean order and stock records in a relational database without duplicates.

* **Revenue & Stock Tracking:** Separates total order value from actual paid revenue (after refunds) and tracks low-stock products.

* **Nightly Data Check:** Runs a scheduled job every night to compare database records against the Shopify API, filling in any missed orders and saving a daily summary report.

* **Web Dashboard:** Displays daily revenue, low-stock alerts, and message queue health through a fast web interface.

* **Queue Recovery & Testing Tools:** Includes command-line scripts to reprocess failed messages and simulate order traffic spikes.

## Tech Stack & AWS Services

* **Backend API:** NestJS (Node.js, TypeScript) running on K3s (Kubernetes) on AWS EC2 (ARM64)

* **Data Processing & Scheduled Jobs:** Python 3.14 running on AWS Lambda and Kubernetes CronJob

* **Frontend Dashboard:** React (Vite, TypeScript, Tailwind CSS, Material UI) hosted on AWS S3 and delivered via AWS CloudFront

* **Database, Queue & Storage:** AWS RDS (PostgreSQL), AWS SQS (with Dead Letter Queue), AWS S3, AWS Secrets Manager 

* **Infrastructure & Deployment:** Terraform, Docker, GitHub Actions, AWS ECR, AWS SSM

## Project Structure

```
├── backend/       # NestJS API (receives webhooks and serves dashboard data)
├── workers/       # Python scripts for AWS Lambda ETL and nightly data checks
├── frontend/      # React web dashboard
├── db/            # PostgreSQL schema and numbered SQL migrations
├── infra/         # Terraform code for AWS resources
├── k8s/           # Kubernetes configuration files for K3s
└── scripts/       # CLI tools for traffic testing and reprocessing failed messages OR manual deployment scripts

```

## Out of Scope

* Supporting multiple Shopify stores or App Store billing

* Multi-server high availability (runs on a single EC2 instance to keep costs low)

* Order fulfillment, shipping label generation, or pushing data back to Shopify

## Frontend CD Setup

Merges to `main` that pass **Frontend CI** automatically trigger [`.github/workflows/frontend-cd.yml`](.github/workflows/frontend-cd.yml), build the frontend bundle, and pause at the `frontend-production` GitHub Environment until at least one reviewer approves deployment to S3 and CloudFront.

1. **Provision the IAM deploy user and inspect Terraform outputs:**
   ```bash
   cd infra
   terraform apply
   terraform output
   ```
2. **Create IAM access keys:** In AWS IAM, generate an access key for the user reported by `frontend_cd_iam_user_name`.
3. **Configure the `frontend-production` GitHub Environment** (`Settings → Environments → New environment` → `frontend-production`):
   * **Required reviewers:** Add at least 1 reviewer.
   * **Deployment branches and tags:** Restrict to `Selected branches and tags` → `main`.
   * **Environment secrets:**
     * `AWS_ACCESS_KEY_ID`
     * `AWS_SECRET_ACCESS_KEY`
   * **Environment variables:**
     * `AWS_REGION` (e.g., `ap-southeast-2`)
     * `S3_BUCKET` (from `terraform output -raw frontend_bucket_name`)
     * `CLOUDFRONT_DIST_ID` (from `terraform output -raw cloudfront_distribution_id`)
     * `DOMAIN_NAME` (optional, defaults to `emercard.id.vn`)

## Backend CD Setup

Merges to `main` that pass **Backend CI** automatically trigger [`.github/workflows/backend-cd.yml`](.github/workflows/backend-cd.yml), build the `linux/arm64` Docker image, and pause at the `backend-production` GitHub Environment until at least one reviewer approves pushing to ECR and rolling out to K3s via SSM.

1. **Provision the IAM deploy user and inspect Terraform outputs:**
   ```bash
   cd infra
   terraform apply
   terraform output
   ```
2. **Create IAM access keys:** In AWS IAM, generate an access key for the user reported by `backend_cd_iam_user_name`.
3. **Configure the `backend-production` GitHub Environment** (`Settings → Environments → New environment` → `backend-production`):
   * **Required reviewers:** Add at least 1 reviewer.
   * **Deployment branches and tags:** Restrict to `Selected branches and tags` → `main`.
   * **Environment secrets:**
     * `AWS_ACCESS_KEY_ID`
     * `AWS_SECRET_ACCESS_KEY`
   * **Environment variables:**
     * `AWS_REGION` (e.g., `ap-southeast-2`)
     * `ECR_REPO` (from `terraform output -raw ecr_repository_name`)
     * `EC2_INSTANCE_ID` (from `terraform output -raw backend_ec2_instance_id`)
     * `DOMAIN_NAME` (optional, defaults to `emercard.id.vn`)

## Workers CD Setup

Merges to `main` that pass **Workers CI** automatically trigger [`.github/workflows/workers-cd.yml`](.github/workflows/workers-cd.yml), package the ARM64 Lambda zip artifact and `linux/arm64` reconciliation worker image, and pause at the `workers-production` GitHub Environment until at least one reviewer approves deploying to AWS Lambda and K3s.

1. **Provision the IAM deploy user and inspect Terraform outputs:**
   ```bash
   cd infra
   terraform apply
   terraform output
   ```
2. **Create IAM access keys:** In AWS IAM, generate an access key for the user reported by `workers_cd_iam_user_name`.
3. **Configure the `workers-production` GitHub Environment** (`Settings → Environments → New environment` → `workers-production`):
   * **Required reviewers:** Add at least 1 reviewer.
   * **Deployment branches and tags:** Restrict to `Selected branches and tags` → `main`.
   * **Environment secrets:**
     * `AWS_ACCESS_KEY_ID`
     * `AWS_SECRET_ACCESS_KEY`
   * **Environment variables:**
     * `AWS_REGION` (e.g., `ap-southeast-2`)
     * `LAMBDA_FUNCTION_NAME` (from `terraform output -raw webhook_worker_lambda_name`)
     * `RECONCILIATION_ECR_REPO` (from `terraform output -raw reconciliation_worker_ecr_repository_name`)
     * `EC2_INSTANCE_ID` (from `terraform output -raw backend_ec2_instance_id`)
