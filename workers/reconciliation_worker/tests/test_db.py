"""Unit tests for PostgreSQL order/refund backfill and reconciliation reports."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from workers.reconciliation_worker.config import UtcDayWindow
from workers.reconciliation_worker.db import (
    map_order_node,
    map_refund_node,
    parse_shopify_gid,
    reconcile_orders,
    upsert_reconciliation_report,
)


def _sample_window() -> UtcDayWindow:
    return UtcDayWindow(
        report_date=date(2026, 12, 12),
        start=datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC),
        end_inclusive=datetime(2026, 12, 12, 23, 59, 59, tzinfo=UTC),
        end_exclusive=datetime(2026, 12, 13, 0, 0, 0, tzinfo=UTC),
    )


def _make_graphql_order(
    order_id: int,
    *,
    name: str = "#1001",
    gross: str = "100.00",
    current: str = "100.00",
    paid: str = "100.00",
    refunded: str = "0.00",
    financial_status: str = "PAID",
    created_at: str = "2026-12-12T10:00:00Z",
    updated_at: str = "2026-12-12T10:05:00Z",
    is_test: bool = False,
    refunds: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": f"gid://shopify/Order/{order_id}",
        "name": name,
        "currencyCode": "USD",
        "totalPriceSet": {"shopMoney": {"amount": gross}},
        "currentTotalPriceSet": {"shopMoney": {"amount": current}},
        "totalReceivedSet": {"shopMoney": {"amount": paid}},
        "totalRefundedSet": {"shopMoney": {"amount": refunded}},
        "displayFinancialStatus": financial_status,
        "displayFulfillmentStatus": "UNFULFILLED",
        "cancelledAt": None,
        "test": is_test,
        "createdAt": created_at,
        "updatedAt": updated_at,
        "refunds": refunds or [],
    }


def _make_graphql_refund(
    refund_id: int,
    *,
    amount: str = "25.00",
    restock_type: str = "RETURN",
    created_at: str = "2026-12-12T12:00:00Z",
) -> dict[str, Any]:
    return {
        "id": f"gid://shopify/Refund/{refund_id}",
        "createdAt": created_at,
        "note": "Partial refund",
        "totalRefundedSet": {"shopMoney": {"amount": amount, "currencyCode": "USD"}},
        "refundLineItems": {"nodes": [{"restockType": restock_type}]},
    }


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
        self._results: list[dict[str, Any]] = []

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        return False

    def execute(self, query: str, params: tuple[Any, ...] | None = None) -> None:
        self.conn.executed.append((query, params))
        normalized = " ".join(query.split())
        self._results = []

        if "FROM public.orders WHERE shopify_order_id = ANY" in normalized:
            ids = set(params[0]) if params else set()
            self._results = [row for oid, row in self.conn.orders.items() if oid in ids]
        elif "FROM public.refunds WHERE shopify_order_id = ANY" in normalized:
            ids = set(params[0]) if params else set()
            self._results = [
                {"shopify_refund_id": rid}
                for rid, row in self.conn.refunds.items()
                if row["shopify_order_id"] in ids
            ]
        elif "INSERT INTO public.orders" in normalized:
            assert params is not None
            oid = params[0]
            existing = self.conn.orders.get(oid)
            if existing is None or existing["shopify_updated_at"] <= params[12]:
                self.conn.orders[oid] = {
                    "shopify_order_id": oid,
                    "order_name": params[1],
                    "currency": params[2],
                    "gross_total_amount": params[3],
                    "current_total_amount": params[4],
                    "paid_amount": params[5],
                    "refunded_amount": params[6],
                    "net_revenue_amount": params[5] - params[6],
                    "financial_status": params[7],
                    "fulfillment_status": params[8],
                    "cancelled_at": params[9],
                    "is_test": params[10],
                    "shopify_created_at": params[11],
                    "shopify_updated_at": params[12],
                }
        elif "INSERT INTO public.refunds" in normalized:
            assert params is not None
            rid = params[0]
            self.conn.refunds[rid] = {
                "shopify_refund_id": rid,
                "shopify_order_id": params[1],
                "currency": params[2],
                "refund_amount": params[3],
                "note": params[4],
                "restock": params[5],
                "processed_at": params[6],
                "shopify_created_at": params[7],
            }
        elif "COALESCE(SUM(gross_total_amount), 0)" in normalized:
            assert params is not None
            start, end_exclusive = params
            matching = [
                row
                for row in self.conn.orders.values()
                if start <= row["shopify_created_at"] < end_exclusive
            ]
            self._results = [
                {
                    "order_count": len(matching),
                    "gross_total_amount": sum(
                        (r["gross_total_amount"] for r in matching), Decimal("0.00")
                    ),
                    "paid_amount": sum(
                        (r["paid_amount"] for r in matching), Decimal("0.00")
                    ),
                    "refunded_amount": sum(
                        (r["refunded_amount"] for r in matching), Decimal("0.00")
                    ),
                    "net_revenue_amount": sum(
                        (r["net_revenue_amount"] for r in matching), Decimal("0.00")
                    ),
                }
            ]
        elif "INSERT INTO public.daily_reconciliation_reports" in normalized:
            assert params is not None
            self.conn.reports[params[0]] = {
                "report_date": params[0],
                "orders_checked": params[1],
                "orders_backfilled": params[2],
                "gross_total_amount": params[3],
                "net_revenue_amount": params[4],
                "s3_report_key": params[5],
                "status": params[6],
            }

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._results)

    def fetchone(self) -> dict[str, Any] | None:
        return self._results[0] if self._results else None


class FakeConnection:
    def __init__(self) -> None:
        self.executed: list[tuple[str, tuple[Any, ...] | None]] = []
        self.orders: dict[int, dict[str, Any]] = {}
        self.refunds: dict[int, dict[str, Any]] = {}
        self.reports: dict[date, dict[str, Any]] = {}
        self.transactions_started = 0
        self.commits = 0
        self.rollbacks = 0

    def transaction(self) -> FakeTransaction:
        return FakeTransaction(self)

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)


def test_parse_shopify_gid_and_mappers() -> None:
    assert parse_shopify_gid("gid://shopify/Order/9001") == 9001
    with pytest.raises(ValueError, match="Invalid Shopify GID"):
        parse_shopify_gid("invalid-gid")

    node = _make_graphql_order(
        9001,
        gross="120.50",
        current="95.50",
        paid="120.50",
        refunded="25.00",
        financial_status="PARTIALLY_REFUNDED",
        is_test=True,
    )
    mapped_order = map_order_node(node)
    assert mapped_order.shopify_order_id == 9001
    assert mapped_order.gross_total_amount == Decimal("120.50")
    assert mapped_order.refunded_amount == Decimal("25.00")
    assert mapped_order.is_test is True

    mapped_refund = map_refund_node(9001, _make_graphql_refund(501))
    assert mapped_refund.shopify_refund_id == 501
    assert mapped_refund.shopify_order_id == 9001
    assert mapped_refund.restock is True


def test_reconcile_orders_backfills_missing_and_skips_up_to_date() -> None:
    conn = FakeConnection()
    # Pre-seed order 1001 as already matching DB state
    conn.orders[1001] = {
        "shopify_order_id": 1001,
        "order_name": "#1001",
        "currency": "USD",
        "gross_total_amount": Decimal("50.00"),
        "current_total_amount": Decimal("50.00"),
        "paid_amount": Decimal("50.00"),
        "refunded_amount": Decimal("0.00"),
        "net_revenue_amount": Decimal("50.00"),
        "financial_status": "PAID",
        "fulfillment_status": "UNFULFILLED",
        "cancelled_at": None,
        "is_test": False,
        "shopify_created_at": datetime(2026, 12, 12, 8, 0, 0, tzinfo=UTC),
        "shopify_updated_at": datetime(2026, 12, 12, 8, 5, 0, tzinfo=UTC),
    }

    nodes = [
        _make_graphql_order(
            1001,
            gross="50.00",
            current="50.00",
            paid="50.00",
            created_at="2026-12-12T08:00:00Z",
            updated_at="2026-12-12T08:05:00Z",
        ),
        _make_graphql_order(
            1002,
            name="#1002",
            gross="100.00",
            current="75.00",
            paid="100.00",
            refunded="25.00",
            financial_status="PARTIALLY_REFUNDED",
            is_test=True,
            refunds=[_make_graphql_refund(7001, amount="25.00")],
        ),
    ]

    summary = reconcile_orders(conn, nodes, _sample_window())

    assert summary.orders_checked == 2
    assert summary.orders_backfilled == 1
    assert summary.backfilled_order_ids == [1002]
    assert summary.order_count == 2
    assert summary.gross_total_amount == Decimal("150.00")
    assert summary.net_revenue_amount == Decimal("125.00")
    assert 1002 in conn.orders
    assert 7001 in conn.refunds
    assert conn.commits == 1


def test_reconcile_orders_does_not_overwrite_newer_webhook_state() -> None:
    conn = FakeConnection()
    # DB already has a newer timestamp from a real-time webhook on Dec 13
    conn.orders[2001] = {
        "shopify_order_id": 2001,
        "order_name": "#2001",
        "currency": "USD",
        "gross_total_amount": Decimal("80.00"),
        "current_total_amount": Decimal("0.00"),
        "paid_amount": Decimal("80.00"),
        "refunded_amount": Decimal("80.00"),
        "net_revenue_amount": Decimal("0.00"),
        "financial_status": "REFUNDED",
        "fulfillment_status": "UNFULFILLED",
        "cancelled_at": None,
        "is_test": False,
        "shopify_created_at": datetime(2026, 12, 12, 9, 0, 0, tzinfo=UTC),
        "shopify_updated_at": datetime(2026, 12, 13, 0, 15, 0, tzinfo=UTC),
    }

    stale_node = _make_graphql_order(
        2001,
        gross="80.00",
        current="80.00",
        paid="80.00",
        refunded="0.00",
        financial_status="PAID",
        created_at="2026-12-12T09:00:00Z",
        updated_at="2026-12-12T09:05:00Z",
    )

    summary = reconcile_orders(conn, [stale_node], _sample_window())

    assert summary.orders_checked == 1
    assert summary.orders_backfilled == 0
    assert summary.backfilled_order_ids == []
    assert conn.orders[2001]["financial_status"] == "REFUNDED"


def test_reconcile_orders_counts_older_order_backfill_but_aggregates_report_date() -> (
    None
):
    conn = FakeConnection()
    # Older order created Dec 10, refunded on Dec 12
    older_order = _make_graphql_order(
        3001,
        gross="90.00",
        current="60.00",
        paid="90.00",
        refunded="30.00",
        financial_status="PARTIALLY_REFUNDED",
        created_at="2026-12-10T11:00:00Z",
        updated_at="2026-12-12T15:00:00Z",
        refunds=[_make_graphql_refund(8001, amount="30.00")],
    )

    summary = reconcile_orders(conn, [older_order], _sample_window())

    assert summary.orders_checked == 1
    assert summary.orders_backfilled == 1
    assert summary.order_count == 0
    assert summary.gross_total_amount == Decimal("0.00")
    assert summary.net_revenue_amount == Decimal("0.00")
    assert 3001 in conn.orders


def test_upsert_reconciliation_report_records_completed_and_failed_statuses() -> None:
    conn = FakeConnection()
    report_date = date(2026, 12, 12)

    upsert_reconciliation_report(
        conn,
        report_date=report_date,
        orders_checked=4,
        orders_backfilled=1,
        gross_total_amount=Decimal("200.00"),
        net_revenue_amount=Decimal("175.00"),
        s3_report_key="reconcile/2026-12-12.json",
        status="completed",
    )
    assert conn.reports[report_date]["status"] == "completed"
    assert conn.reports[report_date]["s3_report_key"] == "reconcile/2026-12-12.json"

    upsert_reconciliation_report(
        conn,
        report_date=report_date,
        orders_checked=0,
        orders_backfilled=0,
        gross_total_amount=Decimal("0.00"),
        net_revenue_amount=Decimal("0.00"),
        s3_report_key=None,
        status="failed",
    )
    assert conn.reports[report_date]["status"] == "failed"
    assert conn.reports[report_date]["s3_report_key"] is None

    with pytest.raises(ValueError, match="status"):
        upsert_reconciliation_report(
            conn,
            report_date=report_date,
            orders_checked=0,
            orders_backfilled=0,
            gross_total_amount=Decimal("0.00"),
            net_revenue_amount=Decimal("0.00"),
            s3_report_key=None,
            status="invalid",
        )
