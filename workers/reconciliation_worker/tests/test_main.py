"""Unit tests for S3 daily report uploader and reconciliation CLI runner."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock

import pytest
from workers.reconciliation_worker.config import ReconciliationConfig, UtcDayWindow
from workers.reconciliation_worker.db import ReconciliationSummary
from workers.reconciliation_worker.main import main, run_reconciliation
from workers.reconciliation_worker.report_s3 import (
    build_report_payload,
    build_s3_report_key,
    upload_daily_report,
)


def _sample_window() -> UtcDayWindow:
    return UtcDayWindow(
        report_date=date(2026, 12, 12),
        start=datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC),
        end_inclusive=datetime(2026, 12, 12, 23, 59, 59, tzinfo=UTC),
        end_exclusive=datetime(2026, 12, 13, 0, 0, 0, tzinfo=UTC),
    )


def _sample_config() -> ReconciliationConfig:
    return ReconciliationConfig(
        database_url="postgresql://user:pass@localhost:5432/telemetry",
        shopify_shop_domain="test-store.myshopify.com",
        shopify_client_id="cid",
        shopify_client_secret="csec",
        shopify_api_version="2026-10",
        s3_bucket="shopify-telemetry-raw-events-123",
        aws_region="ap-southeast-2",
        window=_sample_window(),
    )


def _sample_summary(*, order_count: int = 2) -> ReconciliationSummary:
    return ReconciliationSummary(
        report_date=date(2026, 12, 12),
        orders_checked=3,
        orders_backfilled=1,
        backfilled_order_ids=[1002],
        order_count=order_count,
        gross_total_amount=Decimal("150.00") if order_count else Decimal("0.00"),
        paid_amount=Decimal("150.00") if order_count else Decimal("0.00"),
        refunded_amount=Decimal("25.00") if order_count else Decimal("0.00"),
        net_revenue_amount=Decimal("125.00") if order_count else Decimal("0.00"),
    )


def test_build_s3_report_key_and_upload_daily_report() -> None:
    assert build_s3_report_key(date(2026, 12, 12)) == "reconcile/2026-12-12.json"

    window = _sample_window()
    summary = _sample_summary()
    generated_at = datetime(2026, 12, 13, 1, 0, 5, tzinfo=UTC)
    payload = build_report_payload(summary, window, generated_at=generated_at)

    assert payload["report_date"] == "2026-12-12"
    assert payload["window_start"] == "2026-12-12T00:00:00Z"
    assert payload["window_end"] == "2026-12-13T00:00:00Z"
    assert payload["gross_total_amount"] == "150.00"
    assert payload["net_revenue_amount"] == "125.00"
    assert payload["generated_at"] == "2026-12-13T01:00:05Z"

    s3_client = MagicMock()
    key = upload_daily_report(
        s3_client,
        "my-bucket",
        summary,
        window,
        generated_at=generated_at,
    )

    assert key == "reconcile/2026-12-12.json"
    s3_client.put_object.assert_called_once()
    kwargs = s3_client.put_object.call_args.kwargs
    assert kwargs["Bucket"] == "my-bucket"
    assert kwargs["Key"] == "reconcile/2026-12-12.json"
    assert kwargs["ContentType"] == "application/json"
    assert json.loads(kwargs["Body"].decode("utf-8"))["backfilled_order_ids"] == [1002]


def test_run_reconciliation_happy_path_and_zero_orders(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _sample_config()
    shopify_client = MagicMock()
    shopify_client.fetch_orders_for_window.return_value = []
    s3_client = MagicMock()
    conn = MagicMock()

    zero_summary = _sample_summary(order_count=0)
    reconcile_mock = MagicMock(return_value=zero_summary)
    upsert_report_mock = MagicMock()

    monkeypatch.setattr(
        "workers.reconciliation_worker.main.reconcile_orders", reconcile_mock
    )
    monkeypatch.setattr(
        "workers.reconciliation_worker.main.upsert_reconciliation_report",
        upsert_report_mock,
    )

    result = run_reconciliation(
        cfg,
        shopify_client=shopify_client,
        s3_client=s3_client,
        conn=conn,
    )

    assert result == zero_summary
    shopify_client.fetch_orders_for_window.assert_called_once_with(cfg.window)
    reconcile_mock.assert_called_once_with(conn, [], cfg.window)
    s3_client.put_object.assert_called_once()
    upsert_report_mock.assert_called_once_with(
        conn,
        report_date=date(2026, 12, 12),
        orders_checked=zero_summary.orders_checked,
        orders_backfilled=zero_summary.orders_backfilled,
        gross_total_amount=Decimal("0.00"),
        net_revenue_amount=Decimal("0.00"),
        s3_report_key="reconcile/2026-12-12.json",
        status="completed",
    )


def test_run_reconciliation_records_failed_status_on_s3_or_shopify_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _sample_config()
    shopify_client = MagicMock()
    shopify_client.fetch_orders_for_window.side_effect = RuntimeError("Shopify down")
    s3_client = MagicMock()
    conn = MagicMock()
    upsert_report_mock = MagicMock()

    monkeypatch.setattr(
        "workers.reconciliation_worker.main.upsert_reconciliation_report",
        upsert_report_mock,
    )

    with pytest.raises(RuntimeError, match="Shopify down"):
        run_reconciliation(
            cfg,
            shopify_client=shopify_client,
            s3_client=s3_client,
            conn=conn,
        )

    upsert_report_mock.assert_called_once_with(
        conn,
        report_date=date(2026, 12, 12),
        orders_checked=0,
        orders_backfilled=0,
        gross_total_amount=Decimal("0.00"),
        net_revenue_amount=Decimal("0.00"),
        s3_report_key=None,
        status="failed",
    )


def test_main_returns_zero_on_success_and_one_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _sample_config()
    monkeypatch.setattr(
        "workers.reconciliation_worker.main.load_config",
        lambda *, target_date=None: cfg,
    )
    monkeypatch.setattr(
        "workers.reconciliation_worker.main.run_reconciliation",
        lambda _cfg: _sample_summary(),
    )
    assert main(["--date", "2026-12-12"]) == 0

    def fail_run(_cfg: Any) -> ReconciliationSummary:
        raise RuntimeError("boom")

    monkeypatch.setattr(
        "workers.reconciliation_worker.main.run_reconciliation",
        fail_run,
    )
    assert main(["--date", "2026-12-12"]) == 1
