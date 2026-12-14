"""Unit tests for JSON structured logging in the nightly reconciliation worker."""

from __future__ import annotations

import io
import json
import logging

from workers.reconciliation_worker.logging_config import (
    JsonLogFormatter,
    configure_json_logging,
)


def test_json_log_formatter_formats_info_and_exception_as_single_line_json() -> None:
    formatter = JsonLogFormatter()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)

    logger = logging.getLogger("test.reconciliation.formatter")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False

    logger.info("Reconciliation started for %s", "2026-12-12")
    try:
        raise RuntimeError("Shopify down")
    except RuntimeError:
        logger.exception("Reconciliation failed for %s", "2026-12-12")

    lines = [line for line in stream.getvalue().splitlines() if line.strip()]
    assert len(lines) == 2

    info_record = json.loads(lines[0])
    assert info_record["level"] == "INFO"
    assert info_record["logger"] == "test.reconciliation.formatter"
    assert info_record["message"] == "Reconciliation started for 2026-12-12"
    assert "timestamp" in info_record
    assert "exception" not in info_record

    err_record = json.loads(lines[1])
    assert err_record["level"] == "ERROR"
    assert err_record["message"] == "Reconciliation failed for 2026-12-12"
    assert "RuntimeError: Shopify down" in err_record["exception"]


def test_configure_json_logging_sets_json_formatter_on_root_logger() -> None:
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    original_level = root.level

    try:
        stream = io.StringIO()
        root.handlers = [logging.StreamHandler(stream)]

        configure_json_logging(logging.ERROR)

        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, JsonLogFormatter)
        assert root.level == logging.ERROR

        logging.getLogger("test.reconciliation.root").error(
            "Nightly reconciliation aborted: %s", "boom"
        )
        parsed = json.loads(stream.getvalue().strip())
        assert parsed["level"] == "ERROR"
        assert parsed["message"] == "Nightly reconciliation aborted: boom"
    finally:
        root.handlers = original_handlers
        root.setLevel(original_level)
