#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright (c) 2021 Pytroll developers
#
# Author(s):
#
#   Martin Raspaud <martin.raspaud@smhi.se>
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>
"""Tests for the logging utilities."""

import logging
from unittest import mock

import pytest

from trollflow2.logging import DEFAULT_LOG_CONFIG, logging_on


def test_logging_on_uses_default_config():
    """Test that the default config is used when none is given."""
    with mock.patch("trollflow2.logging.logging.config.dictConfig") as dict_config:
        with logging_on():
            pass
    dict_config.assert_called_once_with(DEFAULT_LOG_CONFIG)


def test_logging_on_keeps_existing_root_handlers():
    """Test that handlers already attached to the root logger are kept."""
    handler = logging.NullHandler()
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        with logging_on():
            assert handler in root.handlers
    finally:
        root.removeHandler(handler)


def test_logging_on_resets_logging_on_exception():
    """Test that the logging is reset even if an exception occurs."""
    with mock.patch("trollflow2.logging.reset_logging") as reset_logging:
        with pytest.raises(Exception, match="Oh no!"):
            with logging_on():
                raise Exception("Oh no!")
    reset_logging.assert_called_once()


def test_logging_to_file(tmp_path):
    """Test that the logs get to a file, with the levels from the config, without duplicate lines."""
    logfile = tmp_path / "mylog"
    log_config_to_file = {"version": 1,
                          "formatters": {"simple": {"format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s"}},
                          "handlers": {"file": {"class": "logging.FileHandler",
                                                "filename": logfile,
                                                "formatter": "simple"}},
                          "loggers":
                              {"": {"level": "WARNING", "handlers": ["file"]},
                               "foo1": {"level": "DEBUG"},
                               "foo2": {"level": "INFO"},
                               }
                          }

    with logging_on(log_config_to_file):
        log_messages(["foo1", "foo2"])
    with open(logfile) as fd:
        file_contents = fd.read()

    assert not duplicate_lines(file_contents)
    assert "root debug" not in file_contents
    assert "foo1 debug" in file_contents
    assert "foo2 debug" not in file_contents
    assert "root info" not in file_contents
    assert "foo1 info" in file_contents
    assert "foo2 info" in file_contents
    assert "root warning" in file_contents
    assert "foo1 warning" in file_contents
    assert "foo2 warning" in file_contents


def log_messages(loggers):
    """Log messages on all levels to the root logger and the given *loggers*."""
    root_logger = logging.getLogger()
    root_logger.debug("root debug")
    root_logger.info("root info")
    root_logger.warning("root warning")

    for log_name in loggers:
        logger = logging.getLogger(log_name)
        logger.debug(f"{log_name} debug")
        logger.info(f"{log_name} info")
        logger.warning(f"{log_name} warning")


def duplicate_lines(contents):
    """Make sure there are no duplicate lines."""
    lines = contents.strip().split("\n")
    return len(lines) != len(set(lines))
