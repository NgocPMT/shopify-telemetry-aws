"""PostgreSQL backfill and daily_reconciliation_reports persistence."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row
from workers.reconciliation_worker.config import UtcDayWindow

_GID_RE = re.compile(r"^gid://shopify/[A-Za-z0-9_]+/(\d+)$")
_VALID_REPORT_STATUSES = ("completed", "failed")

_SELECT_EXISTING_ORDERS_SQL = """
SELECT
    shopify_order_id,
    gross_total_amount,
    paid_amount,
    refunded_amount,
    financial_status,
    shopify_updated_at
FROM public.orders
WHERE shopify_order_id = ANY(%s)
"""

_SELECT_EXISTING_REFUNDS_SQL = """
SELECT shopify_refund_id
FROM public.refunds
WHERE shopify_order_id = ANY(%s)
"""

_UPSERT_ORDER_SQL = """
INSERT INTO public.orders (
    shopify_order_id,
    order_name,
    currency,
    gross_total_amount,
    current_total_amount,
    paid_amount,
    refunded_amount,
    financial_status,
    fulfillment_status,
    cancelled_at,
    is_test,
    shopify_created_at,
    shopify_updated_at
) VALUES (
    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
)
ON CONFLICT (shopify_order_id) DO UPDATE SET
    order_name = EXCLUDED.order_name,
    currency = EXCLUDED.currency,
    gross_total_amount = EXCLUDED.gross_total_amount,
    current_total_amount = EXCLUDED.current_total_amount,
    paid_amount = EXCLUDED.paid_amount,
    refunded_amount = EXCLUDED.refunded_amount,
    financial_status = EXCLUDED.financial_status,
    fulfillment_status = EXCLUDED.fulfillment_status,
    cancelled_at = EXCLUDED.cancelled_at,
    is_test = EXCLUDED.is_test,
    shopify_created_at = EXCLUDED.shopify_created_at,
    shopify_updated_at = EXCLUDED.shopify_updated_at,
    updated_at = NOW()
WHERE public.orders.shopify_updated_at <= EXCLUDED.shopify_updated_at
"""

_UPSERT_REFUND_SQL = """
INSERT INTO public.refunds (
    shopify_refund_id,
    shopify_order_id,
    currency,
    refund_amount,
    note,
    restock,
    processed_at,
    shopify_created_at
) VALUES (
    %s, %s, %s, %s, %s, %s, %s, %s
)
ON CONFLICT (shopify_refund_id) DO UPDATE SET
    currency = EXCLUDED.currency,
    refund_amount = EXCLUDED.refund_amount,
    note = EXCLUDED.note,
    restock = EXCLUDED.restock,
    processed_at = EXCLUDED.processed_at,
    shopify_created_at = EXCLUDED.shopify_created_at
"""

_AGGREGATE_DAY_ORDERS_SQL = """
SELECT
    COUNT(*)::int AS order_count,
    COALESCE(SUM(gross_total_amount), 0)::numeric(12,2) AS gross_total_amount,
    COALESCE(SUM(paid_amount), 0)::numeric(12,2) AS paid_amount,
    COALESCE(SUM(refunded_amount), 0)::numeric(12,2) AS refunded_amount,
    COALESCE(SUM(net_revenue_amount), 0)::numeric(12,2) AS net_revenue_amount
FROM public.orders
WHERE shopify_created_at >= %s
  AND shopify_created_at < %s
"""

_UPSERT_REPORT_SQL = """
INSERT INTO public.daily_reconciliation_reports (
    report_date,
    orders_checked,
    orders_backfilled,
    gross_total_amount,
    net_revenue_amount,
    s3_report_key,
    status
) VALUES (
    %s, %s, %s, %s, %s, %s, %s
)
ON CONFLICT (report_date) DO UPDATE SET
    orders_checked = EXCLUDED.orders_checked,
    orders_backfilled = EXCLUDED.orders_backfilled,
    gross_total_amount = EXCLUDED.gross_total_amount,
    net_revenue_amount = EXCLUDED.net_revenue_amount,
    s3_report_key = EXCLUDED.s3_report_key,
    status = EXCLUDED.status,
    created_at = NOW()
"""


@dataclass(frozen=True, slots=True)
class MappedOrder:
    """Normalized order row ready for public.orders upsert."""

    shopify_order_id: int
    order_name: str | None
    currency: str
    gross_total_amount: Decimal
    current_total_amount: Decimal
    paid_amount: Decimal
    refunded_amount: Decimal
    financial_status: str
    fulfillment_status: str | None
    cancelled_at: datetime | None
    is_test: bool
    shopify_created_at: datetime
    shopify_updated_at: datetime


@dataclass(frozen=True, slots=True)
class MappedRefund:
    """Normalized refund row ready for public.refunds upsert."""

    shopify_refund_id: int
    shopify_order_id: int
    currency: str
    refund_amount: Decimal
    note: str | None
    restock: bool
    processed_at: datetime
    shopify_created_at: datetime


@dataclass(frozen=True, slots=True)
class ReconciliationSummary:
    """Result of order/refund backfill and daily UTC revenue aggregation."""

    report_date: date
    orders_checked: int
    orders_backfilled: int
    backfilled_order_ids: list[int]
    order_count: int
    gross_total_amount: Decimal
    paid_amount: Decimal
    refunded_amount: Decimal
    net_revenue_amount: Decimal


def get_connection(database_url: str) -> psycopg.Connection[dict[str, Any]]:
    """Open a PostgreSQL connection configured with dict_row."""
    return psycopg.connect(database_url, row_factory=dict_row)


def parse_shopify_gid(gid: str) -> int:
    """Extract numeric ID from a Shopify GraphQL Global ID."""
    match = _GID_RE.match(gid.strip())
    if not match:
        raise ValueError(f"Invalid Shopify GID: {gid}")
    return int(match.group(1))


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


def _to_decimal(value: Any, default: str = "0.00") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _money_amount(node: dict[str, Any], field: str) -> Decimal:
    money = (node.get(field) or {}).get("shopMoney") or {}
    return _to_decimal(money.get("amount"))


def map_order_node(node: dict[str, Any]) -> MappedOrder:
    """Map a Shopify GraphQL Order node to a MappedOrder."""
    cancelled_raw = node.get("cancelledAt")
    return MappedOrder(
        shopify_order_id=parse_shopify_gid(str(node["id"])),
        order_name=node.get("name"),
        currency=str(node["currencyCode"]),
        gross_total_amount=_money_amount(node, "totalPriceSet"),
        current_total_amount=_money_amount(node, "currentTotalPriceSet"),
        paid_amount=_money_amount(node, "totalReceivedSet"),
        refunded_amount=_money_amount(node, "totalRefundedSet"),
        financial_status=str(node.get("displayFinancialStatus") or "UNKNOWN"),
        fulfillment_status=node.get("displayFulfillmentStatus"),
        cancelled_at=_parse_ts(cancelled_raw) if cancelled_raw else None,
        is_test=bool(node.get("test", False)),
        shopify_created_at=_parse_ts(str(node["createdAt"])),
        shopify_updated_at=_parse_ts(str(node["updatedAt"])),
    )


def map_refund_node(shopify_order_id: int, node: dict[str, Any]) -> MappedRefund:
    """Map a Shopify GraphQL Refund node to a MappedRefund."""
    money = (node.get("totalRefundedSet") or {}).get("shopMoney") or {}
    line_items = (node.get("refundLineItems") or {}).get("nodes") or []
    restock = any(item.get("restockType") != "NO_RESTOCK" for item in line_items)
    created_at = _parse_ts(str(node["createdAt"]))

    return MappedRefund(
        shopify_refund_id=parse_shopify_gid(str(node["id"])),
        shopify_order_id=shopify_order_id,
        currency=str(money["currencyCode"]),
        refund_amount=_to_decimal(money.get("amount")),
        note=node.get("note"),
        restock=restock,
        processed_at=created_at,
        shopify_created_at=created_at,
    )


def _needs_order_backfill(
    existing: dict[str, Any] | None,
    mapped: MappedOrder,
    mapped_refunds: list[MappedRefund],
    existing_refund_ids: set[int],
) -> bool:
    if existing is None:
        return True

    existing_updated = existing["shopify_updated_at"].astimezone(UTC)
    if existing_updated > mapped.shopify_updated_at:
        return False

    if existing_updated < mapped.shopify_updated_at:
        return True

    if any(r.shopify_refund_id not in existing_refund_ids for r in mapped_refunds):
        return True

    return (
        _to_decimal(existing["gross_total_amount"]) != mapped.gross_total_amount
        or _to_decimal(existing["paid_amount"]) != mapped.paid_amount
        or _to_decimal(existing["refunded_amount"]) != mapped.refunded_amount
    )


def reconcile_orders(
    conn: Any,
    order_nodes: list[dict[str, Any]],
    window: UtcDayWindow,
) -> ReconciliationSummary:
    """Compare Shopify orders against Postgres, backfill gaps, and aggregate day."""
    mapped_pairs = [
        (
            order := map_order_node(node),
            [
                map_refund_node(order.shopify_order_id, ref)
                for ref in (node.get("refunds") or [])
            ],
        )
        for node in order_nodes
    ]
    order_ids = [order.shopify_order_id for order, _ in mapped_pairs]
    backfilled_order_ids: list[int] = []

    with conn.transaction():
        existing_orders: dict[int, dict[str, Any]] = {}
        existing_refund_ids: set[int] = set()

        with conn.cursor() as cur:
            if order_ids:
                cur.execute(_SELECT_EXISTING_ORDERS_SQL, (order_ids,))
                existing_orders = {
                    int(row["shopify_order_id"]): row for row in cur.fetchall()
                }
                cur.execute(_SELECT_EXISTING_REFUNDS_SQL, (order_ids,))
                existing_refund_ids = {
                    int(row["shopify_refund_id"]) for row in cur.fetchall()
                }

            for order, refunds in mapped_pairs:
                existing = existing_orders.get(order.shopify_order_id)
                if existing is not None and (
                    existing["shopify_updated_at"].astimezone(UTC)
                    > order.shopify_updated_at
                ):
                    continue

                if _needs_order_backfill(existing, order, refunds, existing_refund_ids):
                    backfilled_order_ids.append(order.shopify_order_id)

                cur.execute(
                    _UPSERT_ORDER_SQL,
                    (
                        order.shopify_order_id,
                        order.order_name,
                        order.currency,
                        order.gross_total_amount,
                        order.current_total_amount,
                        order.paid_amount,
                        order.refunded_amount,
                        order.financial_status,
                        order.fulfillment_status,
                        order.cancelled_at,
                        order.is_test,
                        order.shopify_created_at,
                        order.shopify_updated_at,
                    ),
                )
                for refund in refunds:
                    cur.execute(
                        _UPSERT_REFUND_SQL,
                        (
                            refund.shopify_refund_id,
                            refund.shopify_order_id,
                            refund.currency,
                            refund.refund_amount,
                            refund.note,
                            refund.restock,
                            refund.processed_at,
                            refund.shopify_created_at,
                        ),
                    )

            cur.execute(
                _AGGREGATE_DAY_ORDERS_SQL,
                (window.start, window.end_exclusive),
            )
            agg = cur.fetchone() or {}

    return ReconciliationSummary(
        report_date=window.report_date,
        orders_checked=len(mapped_pairs),
        orders_backfilled=len(backfilled_order_ids),
        backfilled_order_ids=backfilled_order_ids,
        order_count=int(agg.get("order_count", 0)),
        gross_total_amount=_to_decimal(agg.get("gross_total_amount")),
        paid_amount=_to_decimal(agg.get("paid_amount")),
        refunded_amount=_to_decimal(agg.get("refunded_amount")),
        net_revenue_amount=_to_decimal(agg.get("net_revenue_amount")),
    )


def upsert_reconciliation_report(
    conn: Any,
    *,
    report_date: date,
    orders_checked: int,
    orders_backfilled: int,
    gross_total_amount: Decimal,
    net_revenue_amount: Decimal,
    s3_report_key: str | None,
    status: str,
) -> None:
    """Insert or update a daily_reconciliation_reports row by report_date."""
    if status not in _VALID_REPORT_STATUSES:
        raise ValueError(
            f"Invalid reconciliation report status: {status!r}. "
            f"Expected one of {_VALID_REPORT_STATUSES}."
        )

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            _UPSERT_REPORT_SQL,
            (
                report_date,
                orders_checked,
                orders_backfilled,
                gross_total_amount,
                net_revenue_amount,
                s3_report_key,
                status,
            ),
        )
