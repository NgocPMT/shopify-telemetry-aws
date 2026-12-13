"""Unit tests for order and refund webhook processors."""

from __future__ import annotations

import io
import json
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock

import psycopg.errors
import pytest
from workers.webhook_worker import handler
from workers.webhook_worker.processors.orders import process_order_webhook
from workers.webhook_worker.processors.refunds import process_refund_webhook


class FakeTransaction:
    def __init__(self, conn: FakeConnection) -> None:
        self.conn = conn

    def __enter__(self) -> FakeTransaction:
        self.conn.transactions_started += 1
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        if exc_type is not None:
            self.conn.rollbacks += 1
        else:
            self.conn.commits += 1
        return False


class FakeCursor:
    def __init__(self, conn: FakeConnection) -> None:
        self.conn = conn

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        return False

    def execute(self, query: str, params: tuple[Any, ...] | None = None) -> None:
        if (
            self.conn.raise_on_execute is not None
            and "INSERT INTO public.refunds" in query
        ):
            raise self.conn.raise_on_execute
        self.conn.executed.append((query, params))


class FakeConnection:
    def __init__(self, raise_on_execute: Exception | None = None) -> None:
        self.executed: list[tuple[str, tuple[Any, ...] | None]] = []
        self.raise_on_execute = raise_on_execute
        self.transactions_started = 0
        self.commits = 0
        self.rollbacks = 0

    def __enter__(self) -> FakeConnection:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        return False

    def transaction(self) -> FakeTransaction:
        return FakeTransaction(self)

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)


def _sample_order_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": 5001234567,
        "name": "#1042",
        "currency": "USD",
        "total_price": "125.50",
        "current_total_price": "125.50",
        "subtotal_price": "110.00",
        "total_tax": "15.50",
        "total_discounts": "0.00",
        "financial_status": "paid",
        "fulfillment_status": "fulfilled",
        "cancelled_at": None,
        "test": False,
        "created_at": "2026-01-10T12:00:00Z",
        "updated_at": "2026-01-10T12:05:00Z",
        "refunds": [],
    }
    payload.update(overrides)
    return payload


def _sample_refund_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": 9001234567,
        "order_id": 5001234567,
        "note": "Customer returned item",
        "restock": True,
        "processed_at": "2026-01-11T09:30:00Z",
        "created_at": "2026-01-11T09:30:00Z",
        "transactions": [
            {
                "id": 7001,
                "kind": "refund",
                "status": "success",
                "amount": "25.50",
                "currency": "USD",
            }
        ],
    }
    payload.update(overrides)
    return payload


def test_process_order_create_upserts_with_stale_guard() -> None:
    conn = FakeConnection()
    payload = _sample_order_payload()

    process_order_webhook(conn, payload, "orders/create")

    assert len(conn.executed) == 1
    query, params = conn.executed[0]
    assert "INSERT INTO public.orders" in query
    assert "ON CONFLICT (shopify_order_id) DO UPDATE SET" in query
    assert "public.orders.shopify_updated_at <= EXCLUDED.shopify_updated_at" in query
    assert params == (
        5001234567,
        "#1042",
        "USD",
        Decimal("125.50"),
        Decimal("125.50"),
        Decimal("125.50"),
        Decimal("0.00"),
        "PAID",
        "FULFILLED",
        None,
        False,
        "2026-01-10T12:00:00Z",
        "2026-01-10T12:05:00Z",
    )


def test_process_order_cancelled_maps_cancelled_at_and_refunded_amount() -> None:
    conn = FakeConnection()
    payload = _sample_order_payload(
        financial_status="refunded",
        current_total_price="0.00",
        cancelled_at="2026-01-12T10:00:00Z",
        updated_at="2026-01-12T10:00:00Z",
    )

    process_order_webhook(conn, payload, "orders/cancelled")

    assert len(conn.executed) == 1
    _, params = conn.executed[0]
    assert params is not None
    assert params[4] == Decimal("0.00")  # current_total_amount
    assert params[6] == Decimal("125.50")  # refunded_amount
    assert params[7] == "REFUNDED"
    assert params[9] == "2026-01-12T10:00:00Z"  # cancelled_at


def test_process_refund_create_upserts_refunds_row() -> None:
    conn = FakeConnection()
    payload = _sample_refund_payload()

    process_refund_webhook(conn, payload)

    assert len(conn.executed) == 1
    query, params = conn.executed[0]
    assert "INSERT INTO public.refunds" in query
    assert "ON CONFLICT (shopify_refund_id) DO UPDATE SET" in query
    assert params == (
        9001234567,
        5001234567,
        "USD",
        Decimal("25.50"),
        "Customer returned item",
        True,
        "2026-01-11T09:30:00Z",
        "2026-01-11T09:30:00Z",
    )


def test_refund_fk_violation_propagates_for_sqs_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("S3_RAW_EVENTS_BUCKET", "test-bucket")
    monkeypatch.setenv("DATABASE_URL", "postgresql://test:test@localhost:5432/test")

    fake_conn = FakeConnection(
        raise_on_execute=psycopg.errors.ForeignKeyViolation(
            "insert or update on table refunds violates foreign key constraint"
        )
    )
    monkeypatch.setattr(handler, "get_connection", lambda: fake_conn)

    s3_client = MagicMock()
    s3_client.get_object.return_value = {
        "Body": io.BytesIO(json.dumps(_sample_refund_payload()).encode("utf-8"))
    }
    monkeypatch.setattr(handler, "_get_s3_client", lambda: s3_client)

    event = {
        "Records": [
            {
                "messageId": "msg-refund-early",
                "body": json.dumps(
                    {
                        "webhookId": "wh-refund-1",
                        "eventId": "ev-refund-1",
                        "topic": "refunds/create",
                        "shopDomain": "test.myshopify.com",
                        "apiVersion": "2025-01",
                        "triggeredAt": "2026-01-11T09:30:00Z",
                        "s3RawKey": "raw/refund-1.json",
                    }
                ),
            }
        ]
    }

    result = handler.lambda_handler(event, None)

    assert result == {"batchItemFailures": [{"itemIdentifier": "msg-refund-early"}]}
    assert fake_conn.rollbacks == 1
    assert len(fake_conn.executed) == 1
    assert "status = 'failed'" in fake_conn.executed[0][0]
    assert fake_conn.executed[0][1][1] == "wh-refund-1"


def test_handler_dispatches_orders_and_refunds_topics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("S3_RAW_EVENTS_BUCKET", "test-bucket")
    monkeypatch.setenv("DATABASE_URL", "postgresql://test:test@localhost:5432/test")

    fake_conn = FakeConnection()
    monkeypatch.setattr(handler, "get_connection", lambda: fake_conn)

    payloads = {
        "raw/order-create.json": json.dumps(_sample_order_payload()).encode("utf-8"),
        "raw/order-update.json": json.dumps(
            _sample_order_payload(updated_at="2026-01-10T12:10:00Z")
        ).encode("utf-8"),
        "raw/refund-create.json": json.dumps(_sample_refund_payload()).encode("utf-8"),
    }
    s3_client = MagicMock()
    s3_client.get_object.side_effect = lambda *, Bucket, Key: {
        "Body": io.BytesIO(payloads[Key])
    }
    monkeypatch.setattr(handler, "_get_s3_client", lambda: s3_client)

    event = {
        "Records": [
            {
                "messageId": "msg-1",
                "body": json.dumps(
                    {
                        "webhookId": "wh-1",
                        "topic": "orders/create",
                        "s3RawKey": "raw/order-create.json",
                    }
                ),
            },
            {
                "messageId": "msg-2",
                "body": json.dumps(
                    {
                        "webhookId": "wh-2",
                        "topic": "orders/updated",
                        "s3RawKey": "raw/order-update.json",
                    }
                ),
            },
            {
                "messageId": "msg-3",
                "body": json.dumps(
                    {
                        "webhookId": "wh-3",
                        "topic": "refunds/create",
                        "s3RawKey": "raw/refund-create.json",
                    }
                ),
            },
        ]
    }

    result = handler.lambda_handler(event, None)

    assert result == {"batchItemFailures": []}
    assert fake_conn.commits == 3
    assert len(fake_conn.executed) == 6
    assert "INSERT INTO public.orders" in fake_conn.executed[0][0]
    assert "status = 'processed'" in fake_conn.executed[1][0]
    assert "INSERT INTO public.orders" in fake_conn.executed[2][0]
    assert "status = 'processed'" in fake_conn.executed[3][0]
    assert "INSERT INTO public.refunds" in fake_conn.executed[4][0]
    assert "status = 'processed'" in fake_conn.executed[5][0]


@pytest.mark.parametrize(
    ("raw_financial", "raw_fulfillment", "expected_financial", "expected_fulfillment"),
    [
        ("partially_refunded", "partial", "PARTIALLY_REFUNDED", "PARTIALLY_FULFILLED"),
        (None, None, "PENDING", None),
        ("", "", "PENDING", None),
        (" Paid ", "restocked", "PAID", "RESTOCKED"),
    ],
)
def test_process_order_normalizes_rest_statuses_to_canonical_graphql_enums(
    raw_financial: str | None,
    raw_fulfillment: str | None,
    expected_financial: str,
    expected_fulfillment: str | None,
) -> None:
    conn = FakeConnection()
    payload = _sample_order_payload(
        financial_status=raw_financial,
        fulfillment_status=raw_fulfillment,
    )

    process_order_webhook(conn, payload, "orders/updated")

    assert len(conn.executed) == 1
    _, params = conn.executed[0]
    assert params is not None
    assert params[7] == expected_financial
    assert params[8] == expected_fulfillment
