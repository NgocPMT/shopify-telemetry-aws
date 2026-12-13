"""S3 daily reconciliation summary report builder and uploader."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

from workers.reconciliation_worker.config import UtcDayWindow, utc_now
from workers.reconciliation_worker.db import ReconciliationSummary


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def build_s3_report_key(report_date: date) -> str:
    """Return the deterministic S3 object key for a daily reconciliation report."""
    return f"reconcile/{report_date.isoformat()}.json"


def build_report_payload(
    summary: ReconciliationSummary,
    window: UtcDayWindow,
    *,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Serialize a ReconciliationSummary into a JSON-compatible dictionary."""
    timestamp = generated_at or utc_now()
    return {
        "report_date": summary.report_date.isoformat(),
        "window_start": _iso_utc(window.start),
        "window_end": _iso_utc(window.end_exclusive),
        "orders_checked": summary.orders_checked,
        "orders_backfilled": summary.orders_backfilled,
        "backfilled_order_ids": summary.backfilled_order_ids,
        "order_count": summary.order_count,
        "gross_total_amount": str(summary.gross_total_amount),
        "paid_amount": str(summary.paid_amount),
        "refunded_amount": str(summary.refunded_amount),
        "net_revenue_amount": str(summary.net_revenue_amount),
        "generated_at": _iso_utc(timestamp),
    }


def upload_daily_report(
    s3_client: Any,
    bucket: str,
    summary: ReconciliationSummary,
    window: UtcDayWindow,
    *,
    generated_at: datetime | None = None,
) -> str:
    """Upload the daily reconciliation summary JSON to S3 and return its key."""
    key = build_s3_report_key(summary.report_date)
    payload = build_report_payload(summary, window, generated_at=generated_at)
    body = json.dumps(payload, indent=2).encode("utf-8")

    s3_client.put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="application/json",
    )
    return key
