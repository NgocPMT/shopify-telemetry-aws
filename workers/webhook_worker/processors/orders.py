"""Processor for Shopify order webhooks (create, updated, cancelled)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

_ORDER_UPSERT_SQL = """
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
    shopify_updated_at = EXCLUDED.shopify_updated_at,
    updated_at = NOW()
WHERE public.orders.shopify_updated_at <= EXCLUDED.shopify_updated_at
"""


_FULFILLMENT_STATUS_MAP: dict[str, str] = {
    "partial": "PARTIALLY_FULFILLED",
}


def _normalize_financial_status(value: Any) -> str:
    """Normalize Shopify REST financial_status to canonical uppercase enum."""
    if not isinstance(value, str):
        return "PENDING"
    cleaned = value.strip()
    return cleaned.upper() if cleaned else "PENDING"


def _normalize_fulfillment_status(value: Any) -> str | None:
    """Normalize Shopify REST fulfillment_status to canonical GraphQL enum."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    lowered = cleaned.lower()
    return _FULFILLMENT_STATUS_MAP.get(lowered, cleaned.upper())


def _to_decimal(value: Any, default: str = "0.00") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    return Decimal(str(value))


def _compute_paid_amount(
    payload: dict[str, Any],
    gross_total: Decimal,
    financial_status: str,
) -> Decimal:
    if financial_status in ("PAID", "PARTIALLY_REFUNDED", "REFUNDED"):
        return gross_total
    if payload.get("total_outstanding") is not None:
        outstanding = _to_decimal(payload["total_outstanding"])
        return max(Decimal("0.00"), gross_total - outstanding)
    return Decimal("0.00")


def _compute_refunded_amount(
    payload: dict[str, Any],
    gross_total: Decimal,
    current_total: Decimal,
    financial_status: str,
) -> Decimal:
    refunds = payload.get("refunds")
    if isinstance(refunds, list) and refunds:
        total_refunded = Decimal("0.00")
        for refund in refunds:
            if not isinstance(refund, dict):
                continue
            for tx in refund.get("transactions") or []:
                if not isinstance(tx, dict):
                    continue
                if (
                    tx.get("kind", "refund") == "refund"
                    and tx.get("status", "success") == "success"
                ):
                    total_refunded += _to_decimal(tx.get("amount"))
        if total_refunded > Decimal("0.00"):
            return total_refunded

    if (
        financial_status in ("PARTIALLY_REFUNDED", "REFUNDED")
        and current_total < gross_total
    ):
        return gross_total - current_total

    return Decimal("0.00")


def process_order_webhook(conn: Any, payload: dict[str, Any], topic: str) -> None:
    """Upsert a Shopify order webhook payload into public.orders."""
    if topic not in ("orders/create", "orders/updated", "orders/cancelled"):
        raise ValueError(f"Unsupported order topic: {topic}")

    shopify_order_id = int(payload["id"])
    order_name = payload.get("name")
    currency = str(payload["currency"])
    gross_total = _to_decimal(payload.get("total_price"))
    current_total = _to_decimal(
        payload.get("current_total_price"),
        default=str(gross_total),
    )
    financial_status = _normalize_financial_status(payload.get("financial_status"))
    paid_amount = _compute_paid_amount(payload, gross_total, financial_status)
    refunded_amount = _compute_refunded_amount(
        payload, gross_total, current_total, financial_status
    )
    fulfillment_status = _normalize_fulfillment_status(
        payload.get("fulfillment_status")
    )
    cancelled_at = payload.get("cancelled_at")
    is_test = bool(payload.get("test", False))
    shopify_created_at = payload["created_at"]
    shopify_updated_at = payload.get("updated_at") or shopify_created_at

    with conn.cursor() as cur:
        cur.execute(
            _ORDER_UPSERT_SQL,
            (
                shopify_order_id,
                order_name,
                currency,
                gross_total,
                current_total,
                paid_amount,
                refunded_amount,
                financial_status,
                fulfillment_status,
                cancelled_at,
                is_test,
                shopify_created_at,
                shopify_updated_at,
            ),
        )
