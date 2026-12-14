# Backend API

NestJS (TypeScript) service that ingests verified Shopify webhooks into S3 and SQS, exposes manual Shopify Admin GraphQL sync, and serves cached telemetry read endpoints backed by PostgreSQL.

## Structure

```text
backend/
├── src/
│   ├── database/   # PostgreSQL connection and typed query client
│   ├── health/     # Liveness and database readiness endpoints
│   ├── shopify/    # Shopify OAuth client-credentials and GraphQL client
│   ├── sync/       # Manual store synchronization module
│   ├── telemetry/  # Cached dashboard read endpoints (KPIs, revenue, orders, stock, pipeline)
│   └── webhooks/   # HMAC-verified Shopify webhook ingestion to S3, DB, and SQS
└── test/
    └── integration/
```

See [Local Setup](../docs/local-setup.md#2-backend-api-backend) for running and testing locally.
