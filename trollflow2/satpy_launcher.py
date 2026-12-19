#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright (c) 2019 Pytroll developers
#
# Author(s):
#
#   Martin Raspaud <martin.raspaud@smhi.se>
#   Panu Lahtinen <pnuu+git@iki.fi>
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
"""The satpy launcher.

Listen to Posttroll messages and process each of them with `satpy_cli` in a
separate process. All of it is done with `pytroll-runner`, which passes the
whole message to `satpy_cli` on its standard input; this module only creates
the pytroll-runner configuration from the command line options and the
product list, so that existing product lists and command lines keep working.

The pytroll-runner features this relies on are listed in the documentation.
"""

import argparse
import logging
import sys

import yaml
from pytroll_runner import run_and_publish
from yaml import BaseLoader

from trollflow2.logging import logging_on

logger = logging.getLogger(__name__)
RUNNER_LOGGER_NAME = "pytroll-runner"


def main():
    """Launch trollflow2."""
    launch(sys.argv[1:])


def launch(args_in):
    """Launch the processing."""
    args = parse_args(args_in)
    log_config = _read_log_config(args["log_config"])

    with logging_on(log_config):
        _pass_through_child_output()
        logger.info("Launching Satpy-based runner.")
        if args["threaded"]:
            logger.warning("Threaded processing is no longer supported, "
                           "the messages are processed in separate processes.")
        product_list = _read_product_list(args["product_list"])
        config = create_runner_config(args, product_list)
        try:
            run_and_publish(config, args["test_message"])
        except KeyboardInterrupt:
            logger.info("Interrupted, stopping Trollflow2.")


def _read_log_config(log_config):
    if log_config is not None:
        with open(log_config) as fd:
            log_config = yaml.safe_load(fd.read())
    return log_config


def _read_product_list(fname):
    """Read the product list section of the product list, without constructing any Python objects."""
    with open(fname) as fid:
        config = yaml.load(fid.read(), Loader=BaseLoader)
    return config["product_list"]


def create_runner_config(args, product_list):
    """Create the pytroll-runner configuration for running `satpy_cli` on every message.

    There is no publisher configuration, as the produced files are published
    by the `FilePublisher` worker of the product list.
    """
    return {"subscriber_config": _get_subscriber_config(args, product_list),
            "script": {"command": create_command(args["product_list"], args["log_config"]),
                       "workers": int(product_list.get("runner_workers", 1)),
                       "message": "stdin"}}


def create_command(product_list, log_config=None):
    """Create the command running `satpy_cli` on the message given on its standard input."""
    command = [sys.executable, "-m", "trollflow2.cli", "-p", product_list]
    if log_config is not None:
        command += ["-c", log_config]
    return command + ["--message", "-"]


def _get_subscriber_config(args, product_list):
    """Get the subscriber config from the command line arguments and the product list."""
    return {"topics": args["topic"] or product_list.get("subscribe_topics"),
            "addresses": args["addresses"],
            "nameserver": args["nameserver"],
            "services": "",
            "addr_listener": True}


def _pass_through_child_output():
    """Write the output of the processing, as captured by pytroll-runner, to stderr as-is.

    pytroll-runner logs every line of output of the processes it runs at DEBUG
    level, indented by two spaces. The processes already format their log
    messages, so they are passed through without adding another layer of
    formatting, and pytroll-runner's other log messages are dropped.
    """
    runner_logger = logging.getLogger(RUNNER_LOGGER_NAME)
    runner_logger.disabled = False
    runner_logger.propagate = False
    runner_logger.setLevel(logging.DEBUG)
    runner_logger.addHandler(_ChildOutputHandler())


class _ChildOutputHandler(logging.StreamHandler):
    """Handler writing the output of the child processes as-is."""

    def emit(self, record):
        """Write the output line in *record*."""
        msg = record.getMessage()
        if record.levelno == logging.DEBUG and msg.startswith("  "):
            self.stream.write(msg[2:] + self.terminator)
            self.flush()


def parse_args(args_in):
    """Parse commandline arguments."""
    parser = argparse.ArgumentParser(
        description='Launch trollflow2 processing with Satpy listening on the specified Posttroll topic(s)')
    parser.add_argument("topic", nargs='*',
                        help="Topic to listen to",
                        type=str)
    parser.add_argument("product_list",
                        help="The yaml file with the product list",
                        type=str)
    parser.add_argument("-m", "--test_message",
                        help="File path with the messages used for testing offline, one message per line.",
                        type=str, required=False)
    parser.add_argument("-t", "--threaded",
                        help="Deprecated and ignored, the messages are always processed in separate processes.",
                        action='store_true')

    parser.add_argument("-c", "--log-config",
                        help="Log config file (yaml) to use",
                        type=str, required=False)
    parser.add_argument('-n', "--nameserver", required=False, type=str,
                        help="Nameserver to connect to. Disable by setting to False", default='localhost')
    parser.add_argument('-a', "--addresses", required=False, type=str,
                        help=("Add direct TCP port connection.  Can be used several times: "
                              "'-a tcp://127.0.0.1:12345 -a tcp://123.456.789.0:9013'"),
                        action="append")

    args = vars(parser.parse_args(args_in))
    if args['nameserver'].lower() in ('false', 'off', '0'):
        args['nameserver'] = False

    return args


if __name__ == "__main__":
    main()
