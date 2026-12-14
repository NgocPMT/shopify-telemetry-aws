"""AWS Lambda SQS handler for Shopify webhook events."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from typing import Any

import boto3
from workers.webhook_worker.db import (
    get_connection,
    mark_webhook_failed,
    mark_webhook_processed,
)
from workers.webhook_worker.logging_config import configure_json_logging
from workers.webhook_worker.processors import (
    process_inventory_item_webhook,
    process_inventory_level_webhook,
    process_order_webhook,
    process_refund_webhook,
)
from workers.webhook_worker.s3_loader import load_raw_payload

configure_json_logging()
logger = logging.getLogger(__name__)

TopicProcessor = Callable[[Any, dict[str, Any], str], None]
TOPIC_PROCESSORS: dict[str, TopicProcessor] = {
    "orders/create": process_order_webhook,
    "orders/updated": process_order_webhook,
    "orders/cancelled": process_order_webhook,
    "refunds/create": process_refund_webhook,
    "inventory_items/create": process_inventory_item_webhook,
    "inventory_items/update": process_inventory_item_webhook,
    "inventory_levels/update": process_inventory_level_webhook,
}


def _get_s3_client() -> Any:
    """Create a boto3 S3 client (separated for easy test monkeypatching)."""
    return boto3.client("s3")


def _parse_sqs_body(raw_body: str) -> tuple[str, str, str]:
    """Parse and validate SQS record JSON body."""
    body = json.loads(raw_body)
    if not isinstance(body, dict):
        raise ValueError("SQS record body must be a JSON object")

    webhook_id = body.get("webhookId")
    topic = body.get("topic")
    s3_raw_key = body.get("s3RawKey")

    if not isinstance(webhook_id, str) or not webhook_id:
        raise ValueError("SQS body missing non-empty 'webhookId'")
    if not isinstance(topic, str) or not topic:
        raise ValueError("SQS body missing non-empty 'topic'")
    if not isinstance(s3_raw_key, str) or not s3_raw_key:
        raise ValueError("SQS body missing non-empty 's3RawKey'")

    return webhook_id, topic, s3_raw_key


def _process_record(
    record: dict[str, Any],
    conn: Any,
    s3_client: Any,
    bucket: str,
) -> None:
    """Process a single SQS record inside a DB transaction."""
    webhook_id: str | None = None
    try:
        raw_body = record.get("body")
        if not isinstance(raw_body, str):
            raise ValueError("SQS record missing 'body'")

        # Extract webhookId early if possible so S3/topic errors can still mark failed.
        try:
            parsed = json.loads(raw_body)
            if isinstance(parsed, dict) and isinstance(parsed.get("webhookId"), str):
                webhook_id = parsed["webhookId"] or None
        except json.JSONDecodeError:
            pass

        webhook_id, topic, s3_raw_key = _parse_sqs_body(raw_body)
        payload = load_raw_payload(s3_client, bucket, s3_raw_key)

        processor = TOPIC_PROCESSORS.get(topic)
        if processor is None:
            raise ValueError(f"Unsupported webhook topic: {topic}")

        with conn.transaction():
            processor(conn, payload, topic)
            mark_webhook_processed(conn, webhook_id)
    except Exception as exc:
        logger.exception("Failed processing SQS record %s", record.get("messageId"))
        if webhook_id is not None and conn is not None:
            try:
                with conn.transaction():
                    mark_webhook_failed(conn, webhook_id, str(exc))
            except Exception:
                logger.exception(
                    "Failed to mark webhook_events failed for webhook_id=%s",
                    webhook_id,
                )
        raise


def lambda_handler(
    event: dict[str, Any], context: Any
) -> dict[str, list[dict[str, str]]]:
    """AWS Lambda entrypoint for SQS events with ReportBatchItemFailures."""
    records = event.get("Records") or []
    if not records:
        return {"batchItemFailures": []}

    bucket = os.environ.get("S3_RAW_EVENTS_BUCKET", "")
    s3_client = _get_s3_client()
    batch_item_failures: list[dict[str, str]] = []

    with get_connection() as conn:
        for record in records:
            message_id = str(record.get("messageId", ""))
            try:
                _process_record(record, conn, s3_client, bucket)
            except Exception:
                batch_item_failures.append({"itemIdentifier": message_id})

    return {"batchItemFailures": batch_item_failures}
