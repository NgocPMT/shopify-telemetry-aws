# Database Migrations

PostgreSQL 17 schema managed with [`dbmate`](https://github.com/amacneil/dbmate).

## Local Migration

1. Start PostgreSQL:

   ```bash
   docker compose up -d postgres --wait
   ```

2. Apply pending migrations:

   ```bash
   docker compose run --rm dbmate up
   ```

3. Check migration status:

   ```bash
   docker compose run --rm dbmate status
   ```

4. Roll back the most recent migration (optional):

   ```bash
   docker compose run --rm dbmate down
   ```

## AWS RDS Migration (via SSM Tunnel)

The RDS instance lives in private subnets and is only reachable from the backend EC2 instance. Because the EC2 security group does not expose SSH (port 22), use **AWS Systems Manager (SSM) Session Manager** to port-forward to RDS.

### Quick Run (`scripts/migrate-db.sh`)

`scripts/migrate-db.sh` opens the SSM tunnel automatically, runs `dbmate` (using the local binary or `ghcr.io/amacneil/dbmate:2` via Docker), and closes the tunnel on exit. It auto-loads `scripts/.env` if present and accepts any `dbmate` subcommand (`up` by default):

```bash
RDS_PASSWORD="<password>" ./scripts/migrate-db.sh status
RDS_PASSWORD="<password>" ./scripts/migrate-db.sh up
```

### Prerequisites

- AWS CLI configured with `ssm:StartSession` permissions
- [AWS Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html) (`session-manager-plugin`)
- `dbmate` CLI (or Docker)

### 1. Get the RDS Endpoint and Backend EC2 Instance ID

```bash
terraform -chdir=infra output -raw rds_endpoint

aws ec2 describe-instances \
  --filters "Name=tag:Name,Values=*-backend" "Name=instance-state-name,Values=running" \
  --query "Reservations[0].Instances[0].InstanceId" \
  --output text
```

### 2. Open the SSM Port-Forwarding Tunnel

Forward a local port (`5433` avoids conflicting with local PostgreSQL on `5432`) to the RDS host:

```bash
aws ssm start-session \
  --target "<INSTANCE_ID>" \
  --document-name AWS-StartPortForwardingSessionToRemoteHost \
  --parameters '{
    "host": ["<RDS_HOST_WITHOUT_PORT>"],
    "portNumber": ["5432"],
    "localPortNumber": ["5433"]
  }'
```

Keep this terminal open while running migrations.

### 3. Run Migrations Over SSL

Use `sslmode=require` (rather than `sslmode=verify-full`) when connecting through `127.0.0.1`, since the RDS certificate hostname is `*.rds.amazonaws.com`:

Or with Docker (Linux `--network host`):

```bash
docker run --rm --network host \
  -v "$(pwd)/db:/db" \
  -e DATABASE_URL="$DATABASE_URL" \
  ghcr.io/amacneil/dbmate:2 --migrations-dir /db/migrations --no-dump-schema status

docker run --rm --network host \
  -v "$(pwd)/db:/db" \
  -e DATABASE_URL="$DATABASE_URL" \
  ghcr.io/amacneil/dbmate:2 --migrations-dir /db/migrations --no-dump-schema up
```
