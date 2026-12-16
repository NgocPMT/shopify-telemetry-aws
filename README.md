# Shopify Order & Inventory Telemetry

A single-tenant Shopify telemetry application that ingests store orders, refunds, and inventory updates in real time, archives raw events, reconciles daily totals, and serves sales and stock metrics on a web dashboard.

![Dashboard](docs/dashboard.png)

## Architecture

![AWS Architecture](docs/aws-architecture.png)

Source diagram: [`docs/aws-architecture.drawio`](docs/aws-architecture.drawio)

### Core Flows

- **Real-Time Webhook Ingestion:** Shopify delivers signed order, refund, and inventory webhooks through Route 53 and CloudFront to the NestJS API on EC2 (K3s). The API verifies the signature, archives the raw payload to S3, records deduplicated event state in PostgreSQL, and enqueues a job to SQS.
- **Async Event Processing:** An AWS Lambda worker (Python) in private subnets consumes SQS batches, fetches raw payloads from S3 via a Gateway VPC Endpoint, and upserts normalized order, refund, and inventory records into RDS PostgreSQL. Failed batches redrive to a dead-letter queue after retries.
- **Nightly Reconciliation:** A Kubernetes `CronJob` runs daily at 01:00 UTC to query Shopify Admin GraphQL for the previous UTC day, backfill any missed or stale orders and refunds in RDS, and upload a daily summary report to S3.
- **Web Dashboard & Manual Sync:** The React dashboard is served from S3 behind CloudFront and reads cached metrics from the NestJS API (`/api/*`). Manual full-store syncs can also be triggered on demand via `/api/sync`.

## Tech Stack

- **Frontend:** React, TypeScript, Vite, Tailwind CSS, Material UI (S3 + CloudFront + Route 53 + ACM)
- **Backend API:** NestJS, TypeScript, Kysely (K3s on ARM64 EC2)
- **Workers:** Python 3.14 on AWS Lambda (webhook ETL) and Kubernetes `CronJob` (nightly reconciliation)
- **Data & Messaging:** Amazon RDS (PostgreSQL 17), Amazon SQS (with DLQ), Amazon S3
- **Monitoring & Alerting:** Amazon CloudWatch (Alarms, Logs, Dashboard, CloudWatch Agent, Fluent Bit), Amazon SNS, Route 53 Health Checks
- **Infrastructure & Delivery:** Terraform, Docker, Amazon ECR, AWS SSM, GitHub Actions

## Repository Structure

```text
├── backend/       # NestJS API (webhook ingestion, manual sync, telemetry endpoints)
├── frontend/      # React dashboard (Overview, Orders, Low Stock)
├── workers/       # Python workers (Lambda webhook ETL & K3s nightly reconciliation)
├── db/            # PostgreSQL schema and dbmate migrations
├── infra/         # Terraform configuration for AWS resources
├── k8s/           # K3s Deployment, HPA, Ingress, Service, and CronJob manifests
├── scripts/       # Deployment, RDS migration, and webhook registration scripts
├── docs/          # Architecture diagram and local setup guide
└── .github/       # CI/CD workflows and deployment setup docs
```

## Documentation

- **Local Setup & Provisioning:** [`docs/local-setup.md`](docs/local-setup.md)
- **CI/CD & Environment Setup:** [`.github/workflows/README.md`](.github/workflows/README.md)
- **Database Migrations:** [`db/README.md`](db/README.md)
- **Component Docs:** [`backend/README.md`](backend/README.md) · [`frontend/README.md`](frontend/README.md) · [`workers/webhook_worker/README.md`](workers/webhook_worker/README.md) · [`workers/reconciliation_worker/README.md`](workers/reconciliation_worker/README.md)

## Out of Scope

- Multi-tenant store support or Shopify App Store billing
- Multi-node high availability (runs on a single K3s EC2 node to minimize cost)
- Order fulfillment, shipping labels, or writing data back to Shopify

## Monitoring & Alerting

- **Configuration:** Defined in [`infra/monitoring.tf`](infra/monitoring.tf), [`infra/cloudwatch-agent-config.json`](infra/cloudwatch-agent-config.json), and [`k8s/fluent-bit.yaml`](k8s/fluent-bit.yaml).
- **Email Alerts:** Set `alert_email` in `infra/terraform.tfvars` before `terraform apply`, then confirm **both** SNS subscription emails (`ap-southeast-2` for EC2/RDS/SQS/Lambda/K3s alarms and `us-east-1` for CloudFront/Route 53 alarms).
- **Dashboard & Logs:** View metrics in the `shopify-telemetry-overview` CloudWatch dashboard and structured JSON container logs in `/aws/k3s/shopify-telemetry/containers` (plus Lambda logs in `/aws/lambda/shopify-telemetry-webhook-worker`).
