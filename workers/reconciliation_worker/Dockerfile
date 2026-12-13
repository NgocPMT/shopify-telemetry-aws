FROM python:3.14-slim AS builder

WORKDIR /build

RUN apt-get update \
  && apt-get install -y --no-install-recommends ca-certificates curl \
  && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL -o /tmp/rds-global-bundle.pem \
    https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem \
  && chmod 0644 /tmp/rds-global-bundle.pem

RUN pip install --no-cache-dir --prefix=/install \
    "boto3>=1.35.0" \
    "psycopg[binary]>=3.2.0"

FROM python:3.14-slim AS runner

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PGSSLROOTCERT=/etc/ssl/certs/rds-global-bundle.pem

COPY --from=builder /tmp/rds-global-bundle.pem /etc/ssl/certs/rds-global-bundle.pem
COPY --from=builder /install /usr/local

RUN useradd --create-home --shell /usr/sbin/nologin reconciler \
  && mkdir -p /app/workers/reconciliation_worker \
  && touch /app/workers/__init__.py

COPY --chown=reconciler:reconciler . /app/workers/reconciliation_worker

USER reconciler

CMD ["python", "-m", "workers.reconciliation_worker.main"]
