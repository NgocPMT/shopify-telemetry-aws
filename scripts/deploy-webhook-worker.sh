#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
AWS_REGION="${AWS_REGION:-ap-southeast-2}"
LAMBDA_FUNCTION_NAME="${LAMBDA_FUNCTION_NAME:-shopify-telemetry-webhook-worker}"
LAMBDA_HANDLER="${LAMBDA_HANDLER:-workers.webhook_worker.handler.lambda_handler}"
PYTHON_VERSION="${PYTHON_VERSION:-3.14}"
TARGET_PLATFORM="${TARGET_PLATFORM:-aarch64-manylinux2014}"
BUILD_PACKAGE="${BUILD_PACKAGE:-true}"
ZIP_PATH="${ZIP_PATH:-}"
BUILD_ONLY=false

case "${1:-}" in
  "")
    ;;
  --build-only)
    BUILD_ONLY=true
    ;;
  *)
    echo "Usage: $0 [--build-only]" >&2
    exit 1
    ;;
esac

if [ "$BUILD_PACKAGE" != "true" ] && [ "$BUILD_PACKAGE" != "false" ]; then
  echo "Error: BUILD_PACKAGE must be 'true' or 'false' (got '$BUILD_PACKAGE')." >&2
  exit 1
fi

if [ "$BUILD_PACKAGE" = "false" ] && [ "$BUILD_ONLY" = true ]; then
  echo "Error: Cannot combine BUILD_PACKAGE=false with --build-only." >&2
  exit 1
fi

if [ "$BUILD_PACKAGE" = "true" ]; then
  WORK_DIR="$(mktemp -d)"
  trap 'rm -rf "$WORK_DIR"' EXIT

  BUILD_DIR="$WORK_DIR/package"
  mkdir -p "$BUILD_DIR/workers/webhook_worker"

  if [ -z "$ZIP_PATH" ]; then
    ZIP_PATH="$WORK_DIR/webhook-worker.zip"
  else
    mkdir -p "$(dirname "$ZIP_PATH")"
    ZIP_PATH="$(cd "$(dirname "$ZIP_PATH")" && pwd)/$(basename "$ZIP_PATH")"
  fi

  echo "==> Installing ARM64 ($TARGET_PLATFORM, Python $PYTHON_VERSION) dependencies..."
  # Exclude boto3 because the AWS Lambda Python runtime provides it.
  uv pip install \
    --no-installer-metadata \
    --no-compile-bytecode \
    --python-platform "$TARGET_PLATFORM" \
    --python-version "$PYTHON_VERSION" \
    --target "$BUILD_DIR" \
    "psycopg[binary]>=3.2.0"

  echo "==> Copying webhook_worker package..."
  cp "$REPO_ROOT/workers/webhook_worker/__init__.py" "$BUILD_DIR/workers/webhook_worker/"
  cp "$REPO_ROOT/workers/webhook_worker/db.py" "$BUILD_DIR/workers/webhook_worker/"
  cp "$REPO_ROOT/workers/webhook_worker/handler.py" "$BUILD_DIR/workers/webhook_worker/"
  cp "$REPO_ROOT/workers/webhook_worker/s3_loader.py" "$BUILD_DIR/workers/webhook_worker/"
  cp -R "$REPO_ROOT/workers/webhook_worker/processors" "$BUILD_DIR/workers/webhook_worker/"
  find "$BUILD_DIR" -type d \( -name "__pycache__" -o -name ".pytest_cache" \) -exec rm -rf {} +

  echo "==> Creating deployment archive $ZIP_PATH..."
  rm -f "$ZIP_PATH"
  (
    cd "$BUILD_DIR"
    if command -v zip >/dev/null 2>&1; then
      zip -qr "$ZIP_PATH" .
    else
      python3 -m zipfile -c "$ZIP_PATH" .
    fi
  )

  ls -lh "$ZIP_PATH"

  if [ "$BUILD_ONLY" = true ]; then
    echo "==> Build-only mode: skipping AWS Lambda deploy."
    exit 0
  fi
else
  if [ -z "$ZIP_PATH" ] || [ ! -f "$ZIP_PATH" ]; then
    echo "Error: ZIP_PATH must point to an existing deployment archive when BUILD_PACKAGE=false." >&2
    exit 1
  fi
  ZIP_PATH="$(cd "$(dirname "$ZIP_PATH")" && pwd)/$(basename "$ZIP_PATH")"
  echo "==> Using pre-built deployment archive $ZIP_PATH..."
  ls -lh "$ZIP_PATH"
fi

echo "==> Deploying to Lambda function $LAMBDA_FUNCTION_NAME ($AWS_REGION)..."
aws lambda update-function-code \
  --region "$AWS_REGION" \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --zip-file "fileb://$ZIP_PATH"

echo "==> Waiting for Lambda function update to complete..."
aws lambda wait function-updated \
  --region "$AWS_REGION" \
  --function-name "$LAMBDA_FUNCTION_NAME"

echo "==> Ensuring Lambda handler is set to $LAMBDA_HANDLER..."
aws lambda update-function-configuration \
  --region "$AWS_REGION" \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --handler "$LAMBDA_HANDLER" >/dev/null

aws lambda wait function-updated \
  --region "$AWS_REGION" \
  --function-name "$LAMBDA_FUNCTION_NAME"

echo "==> Webhook worker deployment complete."
