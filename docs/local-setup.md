# Local Setup & Provisioning

## Prerequisites

- **Node.js 24+** & **pnpm** (Backend & Frontend)
- **Python 3.14** & **uv** (Lambda & reconciliation workers)
- **Docker** & **Docker Compose** (Local PostgreSQL 17, `dbmate`, container builds)
- **Terraform >= 1.17** & **AWS CLI** with **Session Manager plugin** (AWS infrastructure & RDS tunnel)

## 1. Local Database (Docker Compose)

Start PostgreSQL 17 and apply schema migrations using `dbmate`:

```bash
cp .env.example .env
docker compose up -d postgres --wait
docker compose run --rm dbmate up
```

See [db/README.md](../db/README.md) for migration status, rollbacks, and remote RDS migration over SSM.

## 2. Backend API (`backend/`)

```bash
cd backend
cp .env.example .env   # Fill in Shopify app credentials, sync secret, and S3/SQS targets
pnpm install
pnpm start:dev         # Runs on http://localhost:3000 with /api prefix
```

Run checks:

```bash
pnpm lint
pnpm typecheck
pnpm test
pnpm test:integration  # Requires running PostgreSQL
```

## 3. Frontend Dashboard (`frontend/`)

Vite proxies `/api` requests to `http://localhost:3000` during local development.

```bash
cd frontend
pnpm install
pnpm dev               # Runs on http://localhost:5173
```

Run checks:

```bash
pnpm lint
pnpm typecheck
pnpm test
pnpm test:integration
```

## 4. Python Workers (`workers/`)

### Webhook Worker (AWS Lambda)

```bash
uv run --project workers/webhook_worker ruff check workers/webhook_worker
uv run --project workers/webhook_worker pytest workers/webhook_worker -v
```

### Nightly Reconciliation Worker (CronJob)

```bash
cd workers/reconciliation_worker
uv sync
uv run ruff check .
uv run pytest

# Run manually against a UTC date (defaults to yesterday UTC)
uv run python -m workers.reconciliation_worker.main --date 2026-12-12
```

## 5. AWS Infrastructure & Shopify Setup

### Provision AWS Resources

Configure Terraform variables in `infra/terraform.tfvars` (see [infra/variables.tf](../infra/variables.tf) for required inputs such as domain, bucket name, RDS password, and Shopify credentials), then apply:

```bash
cd infra
terraform init
terraform apply
```

### Migrate Remote RDS

Once infrastructure is provisioned, apply database migrations to the private RDS instance via the SSM tunnel documented in [db/README.md](../db/README.md#aws-rds-migration-via-ssm-tunnel).

### Register Shopify Webhooks

Idempotently subscribe the store to order, refund, and inventory webhook topics pointing at your deployed `/api/webhooks/shopify` endpoint:

```bash
SHOPIFY_SHOP_DOMAIN="your-store.myshopify.com" \
SHOPIFY_CLIENT_ID="..." \
SHOPIFY_CLIENT_SECRET="..." \
node scripts/register-shopify-webhooks.mjs
```
