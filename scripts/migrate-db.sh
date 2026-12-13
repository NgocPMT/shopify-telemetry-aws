#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
ENV_FILE="${ENV_FILE:-$REPO_ROOT/scripts/.env}"
CALLER_HAS_RDS_PASSWORD=false
CALLER_HAS_DATABASE_URL=false
[ -n "${RDS_PASSWORD:-}" ] && CALLER_HAS_RDS_PASSWORD=true
[ -n "${DATABASE_URL:-}" ] && CALLER_HAS_DATABASE_URL=true

if [ -f "$ENV_FILE" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line#"${line%%[![:space:]]*}"}"
    [ -z "$line" ] && continue
    case "$line" in
      \#*) continue ;;
      export\ *) line="${line#export }" ;;
    esac
    key="${line%%=*}"
    val="${line#*=}"
    key="${key%"${key##*[![:space:]]}"}"
    case "$val" in
      \"*\") val="${val#\"}"; val="${val%\"}" ;;
      \'*\') val="${val#\'}"; val="${val%\'}" ;;
    esac
    if [ -n "$key" ] && [ -z "${!key:-}" ]; then
      export "$key=$val"
    fi
  done < "$ENV_FILE"
fi

AWS_REGION="${AWS_REGION:-ap-southeast-2}"
EC2_TAG_NAME="${EC2_TAG_NAME:-shopify-telemetry-backend}"
RDS_INSTANCE_ID="${RDS_INSTANCE_ID:-shopify-telemetry-db}"
RDS_PORT="${RDS_PORT:-5432}"
LOCAL_PORT="${LOCAL_PORT:-5433}"
TUNNEL_TIMEOUT_SECONDS="${TUNNEL_TIMEOUT_SECONDS:-20}"
RDS_USERNAME="${RDS_USERNAME:-shopify}"
RDS_DB_NAME="${RDS_DB_NAME:-shopify_telemetry}"

if [ "$#" -eq 0 ]; then
  DBMATE_ARGS=("up")
else
  DBMATE_ARGS=("$@")
fi

for cmd in aws session-manager-plugin python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Error: Required command '$cmd' is not installed." >&2
    exit 1
  fi
done

if command -v dbmate >/dev/null 2>&1; then
  DBMATE_RUNNER="local"
elif command -v docker >/dev/null 2>&1; then
  DBMATE_RUNNER="docker"
else
  echo "Error: Neither 'dbmate' nor 'docker' is installed." >&2
  exit 1
fi

if [ -z "${DATABASE_URL:-}" ] && [ -z "${RDS_PASSWORD:-}" ]; then
  echo "Error: Set DATABASE_URL or RDS_PASSWORD (in env or $ENV_FILE) before running migrations." >&2
  exit 1
fi

EC2_INSTANCE_ID="${EC2_INSTANCE_ID:-$(aws ec2 describe-instances \
  --region "$AWS_REGION" \
  --filters "Name=tag:Name,Values=${EC2_TAG_NAME}" "Name=instance-state-name,Values=running" \
  --query 'Reservations[0].Instances[0].InstanceId' \
  --output text)}"

if [ -z "$EC2_INSTANCE_ID" ] || [ "$EC2_INSTANCE_ID" = "None" ]; then
  echo "Error: Could not find running EC2 instance tagged '$EC2_TAG_NAME' in $AWS_REGION." >&2
  exit 1
fi

if [ -z "${RDS_HOST:-}" ]; then
  RDS_ENDPOINT="$(terraform -chdir="$REPO_ROOT/infra" output -raw rds_endpoint 2>/dev/null || true)"
  if [ -n "$RDS_ENDPOINT" ] && [[ "$RDS_ENDPOINT" != *"Warning:"* ]]; then
    RDS_HOST="${RDS_ENDPOINT%%:*}"
  else
    RDS_HOST="$(aws rds describe-db-instances \
      --region "$AWS_REGION" \
      --db-instance-identifier "$RDS_INSTANCE_ID" \
      --query 'DBInstances[0].Endpoint.Address' \
      --output text)"
  fi
fi

RDS_HOST="${RDS_HOST%%:*}"
if [ -z "$RDS_HOST" ] || [ "$RDS_HOST" = "None" ]; then
  echo "Error: Could not resolve RDS endpoint host." >&2
  exit 1
fi

if python3 - "$LOCAL_PORT" <<'PY'
import socket, sys
port = int(sys.argv[1])
with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
    s.settimeout(0.5)
    if s.connect_ex(("127.0.0.1", port)) == 0:
        sys.exit(0)
sys.exit(1)
PY
then
  echo "Error: Local port $LOCAL_PORT is already in use. Set LOCAL_PORT to another port." >&2
  exit 1
fi

TUNNEL_DATABASE_URL="$(python3 - "$LOCAL_PORT" "$RDS_USERNAME" "${RDS_PASSWORD:-}" "$RDS_DB_NAME" "${DATABASE_URL:-}" "$CALLER_HAS_RDS_PASSWORD" "$CALLER_HAS_DATABASE_URL" <<'PY'
import sys
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlparse, urlunparse

local_port, username, password, db_name, raw_url, caller_pw, caller_url = sys.argv[1:8]
use_raw_url = (caller_url == "true" and caller_pw == "false") or (bool(raw_url) and not password)

if use_raw_url:
    parsed = urlparse(raw_url)
    user_part = unquote(parsed.username) if parsed.username else username
    pass_part = unquote(parsed.password) if parsed.password else password
    netloc = f"{quote(user_part, safe='')}"
    if pass_part:
        netloc += f":{quote(pass_part, safe='')}"
    netloc += f"@127.0.0.1:{local_port}"
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["sslmode"] = "require"
    print(urlunparse((parsed.scheme or "postgresql", netloc, parsed.path or f"/{db_name}", "", urlencode(query), "")))
else:
    netloc = f"{quote(username, safe='')}:{quote(password, safe='')}@127.0.0.1:{local_port}"
    print(f"postgresql://{netloc}/{db_name}?sslmode=require")
PY
)"

SSM_LOG="$(mktemp)"
SSM_PID=""

cleanup() {
  if [ -n "$SSM_PID" ]; then
    pkill -TERM -P "$SSM_PID" 2>/dev/null || true
    kill -TERM -- "-$SSM_PID" 2>/dev/null || kill -TERM "$SSM_PID" 2>/dev/null || true
    wait "$SSM_PID" 2>/dev/null || true
  fi
  rm -f "$SSM_LOG"
}
trap cleanup EXIT INT TERM

SSM_PARAMS="$(python3 -c 'import json, sys; print(json.dumps({"host": [sys.argv[1]], "portNumber": [sys.argv[2]], "localPortNumber": [sys.argv[3]]}))' "$RDS_HOST" "$RDS_PORT" "$LOCAL_PORT")"

echo "==> Opening SSM tunnel (127.0.0.1:${LOCAL_PORT} -> ${RDS_HOST}:${RDS_PORT} via ${EC2_INSTANCE_ID})..."
setsid aws ssm start-session \
  --region "$AWS_REGION" \
  --target "$EC2_INSTANCE_ID" \
  --document-name AWS-StartPortForwardingSessionToRemoteHost \
  --parameters "$SSM_PARAMS" \
  >"$SSM_LOG" 2>&1 &
SSM_PID=$!

if ! python3 - "$LOCAL_PORT" "$TUNNEL_TIMEOUT_SECONDS" "$SSM_PID" <<'PY'
import os, socket, sys, time

port = int(sys.argv[1])
timeout = int(sys.argv[2])
pid = int(sys.argv[3])
deadline = time.monotonic() + timeout

while time.monotonic() < deadline:
    try:
        os.kill(pid, 0)
    except OSError:
        sys.exit(2)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        if s.connect_ex(("127.0.0.1", port)) == 0:
            sys.exit(0)
    time.sleep(0.25)

sys.exit(1)
PY
then
  echo "Error: SSM tunnel failed to become ready on 127.0.0.1:${LOCAL_PORT}." >&2
  cat "$SSM_LOG" >&2 || true
  exit 1
fi

echo "==> Running dbmate ${DBMATE_ARGS[*]}..."
if [ "$DBMATE_RUNNER" = "local" ]; then
  DATABASE_URL="$TUNNEL_DATABASE_URL" dbmate \
    --migrations-dir "$REPO_ROOT/db/migrations" \
    --no-dump-schema \
    "${DBMATE_ARGS[@]}"
else
  docker run --rm --network host \
    -v "$REPO_ROOT/db:/db" \
    -e "DATABASE_URL=$TUNNEL_DATABASE_URL" \
    ghcr.io/amacneil/dbmate:2 \
    --migrations-dir /db/migrations \
    --no-dump-schema \
    "${DBMATE_ARGS[@]}"
fi
