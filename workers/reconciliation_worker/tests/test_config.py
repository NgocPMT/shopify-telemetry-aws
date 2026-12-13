"""Unit tests for reconciliation worker configuration and UTC day windows."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from workers.reconciliation_worker.config import (
    load_config,
    resolve_utc_day_window,
)


def _valid_env(**overrides: str) -> dict[str, str]:
    env = {
        "DATABASE_URL": "postgresql://user:pass@localhost:5432/telemetry",
        "SHOPIFY_SHOP_DOMAIN": "Test-Store.myshopify.com",
        "SHOPIFY_CLIENT_ID": "client-id-123",
        "SHOPIFY_CLIENT_SECRET": "client-secret-456",
        "S3_RAW_EVENTS_BUCKET": "shopify-telemetry-raw-events-123",
    }
    env.update(overrides)
    return env


def test_resolve_utc_day_window_defaults_to_yesterday_utc() -> None:
    now = datetime(2026, 12, 13, 0, 5, 0, tzinfo=UTC)
    window = resolve_utc_day_window(now=now)

    assert window.report_date == date(2026, 12, 12)
    assert window.start == datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC)
    assert window.end_inclusive == datetime(2026, 12, 12, 23, 59, 59, tzinfo=UTC)
    assert window.end_exclusive == datetime(2026, 12, 13, 0, 0, 0, tzinfo=UTC)


def test_resolve_utc_day_window_accepts_explicit_date_string() -> None:
    now = datetime(2026, 12, 13, 1, 0, 0, tzinfo=UTC)
    window = resolve_utc_day_window("2026-12-10", now=now)

    assert window.report_date == date(2026, 12, 10)
    assert window.start == datetime(2026, 12, 10, 0, 0, 0, tzinfo=UTC)
    assert window.end_exclusive == datetime(2026, 12, 11, 0, 0, 0, tzinfo=UTC)


def test_resolve_utc_day_window_rejects_invalid_or_future_date() -> None:
    now = datetime(2026, 12, 13, 1, 0, 0, tzinfo=UTC)

    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        resolve_utc_day_window("12/10/2026", now=now)

    with pytest.raises(ValueError, match="future"):
        resolve_utc_day_window("2026-12-14", now=now)


def test_load_config_normalizes_and_applies_defaults() -> None:
    now = datetime(2026, 12, 13, 1, 0, 0, tzinfo=UTC)
    cfg = load_config(_valid_env(), now=now)

    assert cfg.database_url == "postgresql://user:pass@localhost:5432/telemetry"
    assert cfg.shopify_shop_domain == "test-store.myshopify.com"
    assert cfg.shopify_api_version == "2026-10"
    assert cfg.aws_region == "ap-southeast-2"
    assert cfg.s3_bucket == "shopify-telemetry-raw-events-123"
    assert cfg.window.report_date == date(2026, 12, 12)


@pytest.mark.parametrize(
    "missing_key",
    [
        "DATABASE_URL",
        "SHOPIFY_SHOP_DOMAIN",
        "SHOPIFY_CLIENT_ID",
        "SHOPIFY_CLIENT_SECRET",
        "S3_RAW_EVENTS_BUCKET",
    ],
)
def test_load_config_requires_mandatory_env_vars(missing_key: str) -> None:
    env = _valid_env()
    del env[missing_key]

    with pytest.raises(ValueError, match=missing_key):
        load_config(env)


def test_load_config_rejects_invalid_shop_domain_or_api_version() -> None:
    with pytest.raises(ValueError, match="SHOPIFY_SHOP_DOMAIN"):
        load_config(_valid_env(SHOPIFY_SHOP_DOMAIN="https://example.com"))

    with pytest.raises(ValueError, match="SHOPIFY_API_VERSION"):
        load_config(_valid_env(SHOPIFY_API_VERSION="unstable"))
