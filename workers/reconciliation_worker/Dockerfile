FROM --platform=$BUILDPLATFORM python:3.14-slim AS builder

ARG TARGETARCH
WORKDIR /build

RUN python -c "import os, urllib.request; urllib.request.urlretrieve('https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem', '/tmp/rds-global-bundle.pem'); os.chmod('/tmp/rds-global-bundle.pem', 0o644)"

RUN case "${TARGETARCH}" in \
      arm64) PIP_PLATFORM="manylinux_2_17_aarch64" ;; \
      amd64|"") PIP_PLATFORM="manylinux_2_17_x86_64" ;; \
      *) echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
  && pip install --no-cache-dir \
    --target /install \
    --platform "${PIP_PLATFORM}" \
    --only-binary=:all: \
    --python-version 3.14 \
    --implementation cp \
    --abi cp314 \
    "boto3>=1.35.0" \
    "psycopg[binary]>=3.2.0"

RUN mkdir -p /app/workers/reconciliation_worker \
  && touch /app/workers/__init__.py
COPY . /app/workers/reconciliation_worker

FROM python:3.14-slim AS runner

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PGSSLROOTCERT=/etc/ssl/certs/rds-global-bundle.pem

COPY --from=builder /tmp/rds-global-bundle.pem /etc/ssl/certs/rds-global-bundle.pem
COPY --from=builder /install /usr/local/lib/python3.14/site-packages
COPY --from=builder --chown=65534:65534 /app/workers /app/workers

USER 65534:65534

CMD ["python", "-m", "workers.reconciliation_worker.main"]
