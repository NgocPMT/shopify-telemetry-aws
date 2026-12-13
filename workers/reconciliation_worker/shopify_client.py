"""Shopify Admin GraphQL client using client credentials OAuth."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from workers.reconciliation_worker.config import UtcDayWindow

HttpTransport = Callable[[Request, float], tuple[int, bytes]]
_TOKEN_REFRESH_BUFFER_SECONDS = 60.0

ORDERS_BY_WINDOW_QUERY = """
  query ReconcileOrders($first: Int!, $after: String, $query: String!) {
    orders(first: $first, after: $after, query: $query, sortKey: UPDATED_AT) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        id
        name
        currencyCode
        totalPriceSet {
          shopMoney {
            amount
          }
        }
        currentTotalPriceSet {
          shopMoney {
            amount
          }
        }
        totalReceivedSet {
          shopMoney {
            amount
          }
        }
        totalRefundedSet {
          shopMoney {
            amount
          }
        }
        displayFinancialStatus
        displayFulfillmentStatus
        cancelledAt
        test
        createdAt
        updatedAt
        refunds(first: 20) {
          id
          createdAt
          note
          totalRefundedSet {
            shopMoney {
              amount
              currencyCode
            }
          }
          refundLineItems(first: 10) {
            nodes {
              restockType
            }
          }
        }
      }
    }
  }
"""


def _default_transport(req: Request, timeout: float) -> tuple[int, bytes]:
    try:
        with urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return int(resp.status), resp.read()
    except HTTPError as err:
        return int(err.code), err.read()


def build_orders_window_query(window: UtcDayWindow) -> str:
    """Build a Shopify order search query covering the UTC day window."""
    start_iso = window.start.strftime("%Y-%m-%dT%H:%M:%SZ")
    end_iso = window.end_inclusive.strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"updated_at:>={start_iso} updated_at:<={end_iso}"


class ShopifyClient:
    """Authenticates via client credentials grant and executes Admin GraphQL."""

    def __init__(
        self,
        shop_domain: str,
        client_id: str,
        client_secret: str,
        api_version: str = "2026-10",
        *,
        transport: HttpTransport | None = None,
        clock: Callable[[], float] | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.shop_domain = shop_domain
        self.client_id = client_id
        self.client_secret = client_secret
        self.api_version = api_version
        self._transport = transport or _default_transport
        self._clock = clock or time.monotonic
        self._timeout_seconds = timeout_seconds
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0

    def _get_access_token(self) -> str:
        if self._cached_token and self._clock() < self._token_expires_at:
            return self._cached_token

        url = f"https://{self.shop_domain}/admin/oauth/access_token"
        body = urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            }
        ).encode("utf-8")
        req = Request(
            url,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        status, raw = self._transport(req, self._timeout_seconds)
        if status >= 400:
            raise RuntimeError(
                f"Shopify OAuth token request failed ({status}): "
                f"{raw.decode('utf-8', errors='replace')}"
            )

        payload = json.loads(raw.decode("utf-8"))
        token = str(payload["access_token"])
        expires_in = float(payload.get("expires_in", 0))
        ttl = max(0.0, expires_in - _TOKEN_REFRESH_BUFFER_SECONDS)
        self._cached_token = token
        self._token_expires_at = self._clock() + ttl
        return token

    def _execute_graphql(
        self,
        access_token: str,
        query: str,
        variables: dict[str, Any] | None,
    ) -> tuple[int, bytes]:
        url = f"https://{self.shop_domain}/admin/api/{self.api_version}/graphql.json"
        body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
        req = Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-Shopify-Access-Token": access_token,
            },
            method="POST",
        )
        return self._transport(req, self._timeout_seconds)

    def graphql(
        self,
        query: str,
        variables: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute an Admin GraphQL operation, refreshing token on 401."""
        status, raw = self._execute_graphql(self._get_access_token(), query, variables)
        if status == 401:
            self._cached_token = None
            self._token_expires_at = 0.0
            status, raw = self._execute_graphql(
                self._get_access_token(), query, variables
            )

        if status >= 400:
            raise RuntimeError(
                f"Shopify GraphQL request failed ({status}): "
                f"{raw.decode('utf-8', errors='replace')}"
            )

        payload = json.loads(raw.decode("utf-8"))
        errors = payload.get("errors")
        if isinstance(errors, list) and errors:
            messages = "; ".join(str(err.get("message", err)) for err in errors)
            raise RuntimeError(f"Shopify GraphQL error: {messages}")

        data = payload.get("data")
        if data is None or not isinstance(data, dict):
            raise RuntimeError("Shopify GraphQL response did not include data")
        return data

    def fetch_orders_for_window(
        self,
        window: UtcDayWindow,
        *,
        page_size: int = 50,
    ) -> list[dict[str, Any]]:
        """Paginate all Shopify orders updated within the given UTC day window."""
        search_query = build_orders_window_query(window)
        orders: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            data = self.graphql(
                ORDERS_BY_WINDOW_QUERY,
                {
                    "first": page_size,
                    "after": cursor,
                    "query": search_query,
                },
            )
            connection = data["orders"]
            orders.extend(connection.get("nodes") or [])

            page_info = connection.get("pageInfo") or {}
            if not page_info.get("hasNextPage") or not page_info.get("endCursor"):
                break
            cursor = str(page_info["endCursor"])

        return orders
