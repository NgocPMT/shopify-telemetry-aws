#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
AWS_REGION="${AWS_REGION:-ap-southeast-2}"
ECR_REPO="${ECR_REPO:-shopify-telemetry-backend}"
IMAGE_TAG="${IMAGE_TAG:-$(git -C "$REPO_ROOT" rev-parse --short HEAD)}"
BUILD_IMAGE="${BUILD_IMAGE:-true}"
IMAGE_ARCHIVE="${IMAGE_ARCHIVE:-}"
AWS_ACCOUNT_ID="${AWS_ACCOUNT_ID:-$(aws sts get-caller-identity --query Account --output text)}"
ECR_REGISTRY="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
IMAGE_URI="${ECR_REGISTRY}/${ECR_REPO}:${IMAGE_TAG}"

EC2_INSTANCE_ID="${EC2_INSTANCE_ID:-$(aws ec2 describe-instances \
  --region "$AWS_REGION" \
  --filters "Name=tag:Name,Values=shopify-telemetry-backend" "Name=instance-state-name,Values=running" \
  --query 'Reservations[0].Instances[0].InstanceId' \
  --output text)}"

if [ -z "$EC2_INSTANCE_ID" ] || [ "$EC2_INSTANCE_ID" = "None" ]; then
  echo "Error: Could not find running shopify-telemetry-backend EC2 instance." >&2
  exit 1
fi

echo "==> Logging in to ECR ($ECR_REGISTRY)..."
aws ecr get-login-password --region "$AWS_REGION" \
  | docker login --username AWS --password-stdin "$ECR_REGISTRY"

if [ "$BUILD_IMAGE" = "true" ]; then
  echo "==> Building and pushing $IMAGE_URI (linux/arm64)..."
  docker buildx build \
    --platform linux/arm64 \
    --push \
    -t "$IMAGE_URI" \
    "$REPO_ROOT/backend"
else
  if [ -z "$IMAGE_ARCHIVE" ] || [ ! -f "$IMAGE_ARCHIVE" ]; then
    echo "Error: IMAGE_ARCHIVE must point to an existing image tarball when BUILD_IMAGE=false." >&2
    exit 1
  fi

  echo "==> Loading pre-built image from $IMAGE_ARCHIVE..."
  LOADED_IMAGE="$(docker load -i "$IMAGE_ARCHIVE" | sed -n 's/^Loaded image: //p' | tail -n 1)"
  if [ -z "$LOADED_IMAGE" ]; then
    echo "Error: Could not determine loaded image reference from $IMAGE_ARCHIVE." >&2
    exit 1
  fi

  echo "==> Tagging and pushing $IMAGE_URI..."
  docker tag "$LOADED_IMAGE" "$IMAGE_URI"
  docker push "$IMAGE_URI"
fi

echo "==> Rendering K8s manifests..."
DEPLOY_B64="$(sed "s|\${IMAGE_URI}|${IMAGE_URI}|g" "$REPO_ROOT/k8s/deployment.yaml" | base64 -w0)"
SERVICE_B64="$(base64 -w0 "$REPO_ROOT/k8s/service.yaml")"
INGRESS_B64="$(base64 -w0 "$REPO_ROOT/k8s/ingress.yaml")"
HPA_B64="$(base64 -w0 "$REPO_ROOT/k8s/hpa.yaml")"

REMOTE_SCRIPT=$(cat <<EOF
set -eu
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

if ! command -v aws >/dev/null 2>&1; then
  sudo snap install aws-cli --classic
fi

ECR_PASS=\$(aws ecr get-login-password --region ${AWS_REGION})
kubectl create secret docker-registry ecr-pull-secret \
  --docker-server=${ECR_REGISTRY} \
  --docker-username=AWS \
  --docker-password="\${ECR_PASS}" \
  --dry-run=client -o yaml | kubectl apply -f -

TMP_DIR=\$(mktemp -d)
trap 'rm -rf "\$TMP_DIR"' EXIT
echo "${DEPLOY_B64}" | base64 -d > "\$TMP_DIR/deployment.yaml"
echo "${SERVICE_B64}" | base64 -d > "\$TMP_DIR/service.yaml"
echo "${INGRESS_B64}" | base64 -d > "\$TMP_DIR/ingress.yaml"
echo "${HPA_B64}" | base64 -d > "\$TMP_DIR/hpa.yaml"

kubectl apply -f "\$TMP_DIR/"
kubectl rollout status deployment/backend --timeout=120s
EOF
)

PARAMS_JSON="$(python3 -c 'import json, sys; print(json.dumps({"commands": [sys.argv[1]]}))' "$REMOTE_SCRIPT")"

echo "==> Deploying to K3s on $EC2_INSTANCE_ID via SSM..."
COMMAND_ID="$(aws ssm send-command \
  --region "$AWS_REGION" \
  --instance-ids "$EC2_INSTANCE_ID" \
  --document-name "AWS-RunShellScript" \
  --parameters "$PARAMS_JSON" \
  --query 'Command.CommandId' \
  --output text)"

aws ssm wait command-executed \
  --region "$AWS_REGION" \
  --command-id "$COMMAND_ID" \
  --instance-id "$EC2_INSTANCE_ID" || true

STATUS="$(aws ssm get-command-invocation \
  --region "$AWS_REGION" \
  --command-id "$COMMAND_ID" \
  --instance-id "$EC2_INSTANCE_ID" \
  --query 'Status' \
  --output text)"

aws ssm get-command-invocation \
  --region "$AWS_REGION" \
  --command-id "$COMMAND_ID" \
  --instance-id "$EC2_INSTANCE_ID" \
  --query '[Status,StandardOutputContent,StandardErrorContent]' \
  --output text

if [ "$STATUS" != "Success" ]; then
  echo "SSM deployment failed with status: $STATUS" >&2
  exit 1
fi

echo "==> Deployed $IMAGE_URI successfully."
