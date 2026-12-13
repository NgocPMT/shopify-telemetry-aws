# Nightly Reconciliation Worker

Python 3.14 Kubernetes `CronJob` worker that reconciles the previous UTC day against Shopify Admin GraphQL, backfills missed or stale `orders` and `refunds` into PostgreSQL, writes a daily JSON summary report to S3 (`reconcile/YYYY-MM-DD.json`), and updates `public.daily_reconciliation_reports`.

## Local Development

```bash
cd workers/reconciliation_worker
uv sync
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

## CLI Usage

```bash
# Reconcile yesterday (UTC)
uv run python -m workers.reconciliation_worker.main

# Backfill/reconcile a specific UTC date
uv run python -m workers.reconciliation_worker.main --date 2026-12-12
```
