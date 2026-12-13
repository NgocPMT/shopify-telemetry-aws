"""CLI entrypoint for the nightly Shopify reconciliation worker."""

from __future__ import annotations

import argparse
import json
import logging
from contextlib import nullcontext
from decimal import Decimal
from typing import Any

import boto3
from workers.reconciliation_worker.config import ReconciliationConfig, load_config
from workers.reconciliation_worker.db import (
    ReconciliationSummary,
    get_connection,
    reconcile_orders,
    upsert_reconciliation_report,
)
from workers.reconciliation_worker.report_s3 import upload_daily_report
from workers.reconciliation_worker.shopify_client import ShopifyClient

logger = logging.getLogger(__name__)


def _execute_with_connection(
    cfg: ReconciliationConfig,
    db_conn: Any,
    shopify: ShopifyClient,
    s3: Any,
) -> ReconciliationSummary:
    summary: ReconciliationSummary | None = None
    try:
        orders = shopify.fetch_orders_for_window(cfg.window)
        summary = reconcile_orders(db_conn, orders, cfg.window)
        s3_key = upload_daily_report(s3, cfg.s3_bucket, summary, cfg.window)
        upsert_reconciliation_report(
            db_conn,
            report_date=cfg.window.report_date,
            orders_checked=summary.orders_checked,
            orders_backfilled=summary.orders_backfilled,
            gross_total_amount=summary.gross_total_amount,
            net_revenue_amount=summary.net_revenue_amount,
            s3_report_key=s3_key,
            status="completed",
        )
        return summary
    except Exception:
        logger.exception(
            "Reconciliation failed for %s", cfg.window.report_date.isoformat()
        )
        try:
            upsert_reconciliation_report(
                db_conn,
                report_date=cfg.window.report_date,
                orders_checked=summary.orders_checked if summary else 0,
                orders_backfilled=summary.orders_backfilled if summary else 0,
                gross_total_amount=(
                    summary.gross_total_amount if summary else Decimal("0.00")
                ),
                net_revenue_amount=(
                    summary.net_revenue_amount if summary else Decimal("0.00")
                ),
                s3_report_key=None,
                status="failed",
            )
        except Exception:
            logger.exception("Failed to record failed reconciliation status in DB")
        raise


def run_reconciliation(
    cfg: ReconciliationConfig,
    *,
    shopify_client: ShopifyClient | None = None,
    s3_client: Any | None = None,
    conn: Any | None = None,
) -> ReconciliationSummary:
    """Execute Shopify reconciliation, S3 report upload, and DB report upsert."""
    shopify = shopify_client or ShopifyClient(
        cfg.shopify_shop_domain,
        cfg.shopify_client_id,
        cfg.shopify_client_secret,
        cfg.shopify_api_version,
    )
    s3 = s3_client or boto3.client("s3", region_name=cfg.aws_region)

    conn_ctx = (
        nullcontext(conn) if conn is not None else get_connection(cfg.database_url)
    )
    with conn_ctx as db_conn:
        return _execute_with_connection(cfg, db_conn, shopify, s3)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reconcile Shopify orders and refunds for a UTC day."
    )
    parser.add_argument(
        "--date",
        dest="target_date",
        default=None,
        help="Target UTC date (YYYY-MM-DD). Defaults to yesterday UTC.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Parse CLI args, run reconciliation, and return exit code."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = _parse_args(argv)

    try:
        cfg = load_config(target_date=args.target_date)
        summary = run_reconciliation(cfg)
    except Exception as exc:
        logger.error("Nightly reconciliation aborted: %s", exc)
        return 1

    print(
        json.dumps(
            {
                "report_date": summary.report_date.isoformat(),
                "orders_checked": summary.orders_checked,
                "orders_backfilled": summary.orders_backfilled,
                "order_count": summary.order_count,
                "gross_total_amount": str(summary.gross_total_amount),
                "net_revenue_amount": str(summary.net_revenue_amount),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
