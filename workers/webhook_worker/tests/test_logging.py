"""Unit tests for JSON structured logging in the webhook Lambda worker."""

from __future__ import annotations

import io
import json
import logging

from workers.webhook_worker.logging_config import (
    JsonLogFormatter,
    configure_json_logging,
)


def test_json_log_formatter_formats_info_and_exception_as_single_line_json() -> None:
    formatter = JsonLogFormatter()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)

    logger = logging.getLogger("test.webhook.formatter")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False

    logger.info("Processed webhook %s", "wh-123")
    try:
        raise ValueError("bad payload")
    except ValueError:
        logger.exception("Failed processing SQS record %s", "msg-1")

    lines = [line for line in stream.getvalue().splitlines() if line.strip()]
    assert len(lines) == 2

    info_record = json.loads(lines[0])
    assert info_record["level"] == "INFO"
    assert info_record["logger"] == "test.webhook.formatter"
    assert info_record["message"] == "Processed webhook wh-123"
    assert "timestamp" in info_record
    assert "exception" not in info_record

    err_record = json.loads(lines[1])
    assert err_record["level"] == "ERROR"
    assert err_record["message"] == "Failed processing SQS record msg-1"
    assert "ValueError: bad payload" in err_record["exception"]


def test_configure_json_logging_updates_preexisting_root_handlers() -> None:
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    original_level = root.level

    try:
        stream = io.StringIO()
        existing_handler = logging.StreamHandler(stream)
        root.handlers = [existing_handler]

        configure_json_logging(logging.WARNING)

        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, JsonLogFormatter)
        assert root.level == logging.WARNING

        logging.getLogger("test.webhook.root").warning("Queue retry %d", 2)
        parsed = json.loads(stream.getvalue().strip())
        assert parsed["level"] == "WARNING"
        assert parsed["message"] == "Queue retry 2"
    finally:
        root.handlers = original_handlers
        root.setLevel(original_level)


def test_configure_json_logging_adds_handler_when_root_has_none() -> None:
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    original_level = root.level

    try:
        root.handlers = []
        configure_json_logging()

        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, JsonLogFormatter)
    finally:
        root.handlers = original_handlers
        root.setLevel(original_level)
