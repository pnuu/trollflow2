"""Tests for the logging setup."""

import logging

from trollflow2.logging import DEFAULT_LOG_CONFIG, read_log_config, setup_logging


def test_read_log_config(tmp_path):
    """Test reading the log config."""
    filename = tmp_path / "log.yaml"
    filename.write_text("version: 1\nroot:\n  level: INFO\n")
    assert read_log_config(filename) == {"version": 1, "root": {"level": "INFO"}}
    assert read_log_config(None) is DEFAULT_LOG_CONFIG


def test_setup_logging_keeps_existing_handlers(caplog):
    """Test that the handlers already on the root logger keep working."""
    setup_logging({"version": 1, "disable_existing_loggers": False, "root": {"level": "INFO"}})
    logging.getLogger("trollflow2.test").info("still captured")
    assert "still captured" in caplog.text
    assert logging.getLogger().level == logging.INFO
