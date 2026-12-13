"""Unit tests for Shopify Admin GraphQL client and OAuth token lifecycle."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qs
from urllib.request import Request

import pytest
from workers.reconciliation_worker.config import UtcDayWindow
from workers.reconciliation_worker.shopify_client import (
    ShopifyClient,
    build_orders_window_query,
)


def _sample_window() -> UtcDayWindow:
    return UtcDayWindow(
        report_date=date(2026, 12, 12),
        start=datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC),
        end_inclusive=datetime(2026, 12, 12, 23, 59, 59, tzinfo=UTC),
        end_exclusive=datetime(2026, 12, 13, 0, 0, 0, tzinfo=UTC),
    )


def test_build_orders_window_query_formats_utc_bounds() -> None:
    query = build_orders_window_query(_sample_window())
    assert "updated_at:>=2026-12-12T00:00:00Z" in query
    assert "updated_at:<=2026-12-12T23:59:59Z" in query


def test_shopify_client_caches_token_and_paginates_orders() -> None:
    calls: list[tuple[str, dict[str, str], dict[str, Any]]] = []
    now = 1000.0

    def transport(req: Request, timeout: float) -> tuple[int, bytes]:
        assert timeout == 30.0
        headers = {k.lower(): v for k, v in req.header_items()}
        raw = req.data or b""
        if req.full_url.endswith("/admin/oauth/access_token"):
            parsed = parse_qs(raw.decode("utf-8"))
            calls.append(("oauth", headers, parsed))
            return 200, json.dumps(
                {
                    "access_token": "tok-1",
                    "scope": "read_orders",
                    "expires_in": 3600,
                }
            ).encode("utf-8")

        payload = json.loads(raw.decode("utf-8"))
        calls.append(("graphql", headers, payload))
        after = payload["variables"].get("after")
        if after is None:
            return 200, json.dumps(
                {
                    "data": {
                        "orders": {
                            "pageInfo": {"hasNextPage": True, "endCursor": "c1"},
                            "nodes": [{"id": "gid://shopify/Order/1"}],
                        }
                    }
                }
            ).encode("utf-8")
        return 200, json.dumps(
            {
                "data": {
                    "orders": {
                        "pageInfo": {"hasNextPage": False, "endCursor": "c2"},
                        "nodes": [{"id": "gid://shopify/Order/2"}],
                    }
                }
            }
        ).encode("utf-8")

    client = ShopifyClient(
        "test-store.myshopify.com",
        "cid",
        "csec",
        "2026-10",
        transport=transport,
        clock=lambda: now,
    )
    orders = client.fetch_orders_for_window(_sample_window(), page_size=1)

    assert [o["id"] for o in orders] == [
        "gid://shopify/Order/1",
        "gid://shopify/Order/2",
    ]
    assert [c[0] for c in calls] == ["oauth", "graphql", "graphql"]
    assert calls[0][2]["grant_type"] == ["client_credentials"]
    assert calls[1][1]["x-shopify-access-token"] == "tok-1"


def test_shopify_client_refreshes_token_on_401() -> None:
    token_count = 0
    graphql_attempts = 0

    def transport(req: Request, _timeout: float) -> tuple[int, bytes]:
        nonlocal token_count, graphql_attempts
        if req.full_url.endswith("/admin/oauth/access_token"):
            token_count += 1
            return 200, json.dumps(
                {
                    "access_token": f"tok-{token_count}",
                    "scope": "read_orders",
                    "expires_in": 3600,
                }
            ).encode("utf-8")

        graphql_attempts += 1
        token = req.get_header("X-shopify-access-token")
        if token == "tok-1":
            return 401, b"Unauthorized"
        return 200, json.dumps({"data": {"ok": True}}).encode("utf-8")

    client = ShopifyClient(
        "test-store.myshopify.com",
        "cid",
        "csec",
        transport=transport,
        clock=lambda: 100.0,
    )
    result = client.graphql("query { ok }")

    assert result == {"ok": True}
    assert token_count == 2
    assert graphql_attempts == 2


def test_shopify_client_raises_on_graphql_errors_and_http_errors() -> None:
    def error_transport(req: Request, _timeout: float) -> tuple[int, bytes]:
        if req.full_url.endswith("/admin/oauth/access_token"):
            return 200, json.dumps(
                {
                    "access_token": "tok-1",
                    "scope": "read_orders",
                    "expires_in": 3600,
                }
            ).encode("utf-8")
        return 200, json.dumps({"errors": [{"message": "Access denied"}]}).encode(
            "utf-8"
        )

    client = ShopifyClient(
        "test-store.myshopify.com",
        "cid",
        "csec",
        transport=error_transport,
        clock=lambda: 100.0,
    )
    with pytest.raises(RuntimeError, match="Access denied"):
        client.graphql("query { orders { nodes { id } } }")

    def http_fail_transport(_req: Request, _timeout: float) -> tuple[int, bytes]:
        return 500, b"Internal Server Error"

    bad_client = ShopifyClient(
        "test-store.myshopify.com",
        "cid",
        "csec",
        transport=http_fail_transport,
    )
    with pytest.raises(RuntimeError, match="500"):
        bad_client.graphql("query { ok }")
