"""Configuration and UTC reconciliation window helpers."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

DEFAULT_API_VERSION = "2026-10"
DEFAULT_AWS_REGION = "ap-southeast-2"
_SHOP_DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.myshopify\.com$")
_API_VERSION_RE = re.compile(r"^\d{4}-\d{2}$")


@dataclass(frozen=True, slots=True)
class UtcDayWindow:
    """UTC day boundaries for Shopify queries and PostgreSQL aggregation."""

    report_date: date
    start: datetime
    end_inclusive: datetime
    end_exclusive: datetime


@dataclass(frozen=True, slots=True)
class ReconciliationConfig:
    """Validated runtime configuration for the nightly reconciliation job."""

    database_url: str
    shopify_shop_domain: str
    shopify_client_id: str
    shopify_client_secret: str
    shopify_api_version: str
    s3_bucket: str
    aws_region: str
    window: UtcDayWindow


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(tz=UTC)


def _require_non_empty(env: Mapping[str, str], key: str) -> str:
    raw = env.get(key)
    if raw is None or not raw.strip():
        raise ValueError(f"{key} environment variable is required")
    return raw.strip()


def resolve_utc_day_window(
    target_date: str | date | None = None,
    *,
    now: datetime | None = None,
) -> UtcDayWindow:
    """Resolve the UTC day window for target_date (defaults to yesterday UTC)."""
    current_utc = (now or utc_now()).astimezone(UTC)
    today_utc = current_utc.date()

    if target_date is None:
        report_date = today_utc - timedelta(days=1)
    elif isinstance(target_date, datetime):
        report_date = target_date.astimezone(UTC).date()
    elif isinstance(target_date, date):
        report_date = target_date
    else:
        try:
            report_date = date.fromisoformat(target_date.strip())
        except ValueError as exc:
            raise ValueError("Target date must match YYYY-MM-DD") from exc

    if report_date > today_utc:
        raise ValueError(
            f"Target date {report_date.isoformat()} cannot be in the future"
        )

    start = datetime.combine(report_date, time(0, 0, 0), tzinfo=UTC)
    end_inclusive = datetime.combine(report_date, time(23, 59, 59), tzinfo=UTC)
    end_exclusive = start + timedelta(days=1)

    return UtcDayWindow(
        report_date=report_date,
        start=start,
        end_inclusive=end_inclusive,
        end_exclusive=end_exclusive,
    )


def load_config(
    env: Mapping[str, str] | None = None,
    *,
    target_date: str | date | None = None,
    now: datetime | None = None,
) -> ReconciliationConfig:
    """Validate required environment variables and return ReconciliationConfig."""
    source: Mapping[str, str] = os.environ if env is None else env

    database_url = _require_non_empty(source, "DATABASE_URL")
    shop_domain = _require_non_empty(source, "SHOPIFY_SHOP_DOMAIN").lower()
    if not _SHOP_DOMAIN_RE.match(shop_domain):
        raise ValueError(
            "SHOPIFY_SHOP_DOMAIN must be a valid *.myshopify.com hostname "
            "without protocol"
        )

    client_id = _require_non_empty(source, "SHOPIFY_CLIENT_ID")
    client_secret = _require_non_empty(source, "SHOPIFY_CLIENT_SECRET")

    raw_version = source.get("SHOPIFY_API_VERSION", "").strip()
    api_version = raw_version or DEFAULT_API_VERSION
    if not _API_VERSION_RE.match(api_version):
        raise ValueError("SHOPIFY_API_VERSION must match YYYY-MM")

    s3_bucket = _require_non_empty(source, "S3_RAW_EVENTS_BUCKET")
    aws_region = source.get("AWS_REGION", "").strip() or DEFAULT_AWS_REGION

    window = resolve_utc_day_window(target_date=target_date, now=now)

    return ReconciliationConfig(
        database_url=database_url,
        shopify_shop_domain=shop_domain,
        shopify_client_id=client_id,
        shopify_client_secret=client_secret,
        shopify_api_version=api_version,
        s3_bucket=s3_bucket,
        aws_region=aws_region,
        window=window,
    )
