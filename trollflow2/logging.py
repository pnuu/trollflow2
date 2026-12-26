# Copyright (c) 2019-2026 Pytroll developers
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
"""Logging setup."""

import logging
import logging.config

import yaml

DEFAULT_LOG_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"pytroll": {"format": "[%(levelname)s: %(asctime)s : %(name)s] %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "pytroll"}},
    "root": {"level": "DEBUG", "handlers": ["console"]},
}


def read_log_config(filename):
    """Read the log configuration from the YAML file *filename*, or get the default if it is None."""
    if filename is None:
        return DEFAULT_LOG_CONFIG
    with open(filename) as fid:
        return yaml.safe_load(fid)


def setup_logging(config=None):
    """Configure logging with the dictionary *config*, or with the default configuration.

    The handlers already on the root logger, such as those of pytest, are kept.
    """
    root = logging.getLogger()
    previous = list(root.handlers)
    logging.config.dictConfig(config or DEFAULT_LOG_CONFIG)
    for handler in previous:
        if handler not in root.handlers:
            root.addHandler(handler)
