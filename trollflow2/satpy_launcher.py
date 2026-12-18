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
separate process. Subscribing to the messages and starting the processes is
done with `pytroll-runner`; this module only adapts the incoming messages and
the product list to it, so that existing product lists and command line
options keep working.
"""

import argparse
import logging
import signal
import sys
import threading
from contextlib import closing

import yaml
from posttroll.message import Message
from posttroll.subscriber import create_subscriber_from_dict_config
from pytroll_runner import run_on_messages
from yaml import BaseLoader

from trollflow2.cli import encode_message_data
from trollflow2.dict_tools import gen_dict_extract
from trollflow2.launcher import VALID_MESSAGE_TYPES
from trollflow2.logging import logging_on

logger = logging.getLogger(__name__)
# The message key used for passing the original message data to `satpy_cli`
MESSAGE_DATA_KEY = "_trollflow2_message_data"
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
        command = create_command(args["product_list"], args["log_config"],
                                 product_list.get("runner_workers", 1))
        if args["test_message"]:
            messages = read_messages(args["test_message"])
        else:
            messages = generate_messages(_get_subscriber_config(args, product_list))
        try:
            for _ in run_on_messages(command, filter(None, map(adapt_message, messages))):
                pass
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


def create_command(product_list, log_config=None, workers=1):
    """Create the pytroll-runner command for running `satpy_cli` on a message.

    pytroll-runner fills in the message data using `str.format` and splits the
    command on whitespace, so the paths, including the one to the Python
    interpreter, can't contain whitespace.
    """
    paths = [sys.executable, product_list] + ([] if log_config is None else [log_config])
    for path in paths:
        if any(char.isspace() for char in path):
            raise ValueError(f"The path {path!r} contains whitespace, which is not supported.")
    command = f"{sys.executable} -m trollflow2.cli -p {_escape_braces(product_list)}"
    if log_config is not None:
        command += f" -c {_escape_braces(log_config)}"
    command += " --message-data {" + MESSAGE_DATA_KEY + "}"
    return {"command": command, "workers": int(workers)}


def _escape_braces(text):
    return text.replace("{", "{{").replace("}", "}}")


def adapt_message(msg):
    """Adapt the Posttroll message *msg* to pytroll-runner.

    pytroll-runner passes the files of a `file` or `dataset` message to the
    command and nothing else of the message, so every accepted message is
    converted to a `dataset` message with the original message data encoded in
    it. `satpy_cli` decodes the data, and reads the input files and the
    metadata from there.

    Returns:
        The adapted message, or None if the message should not be processed.
    """
    if msg.type not in VALID_MESSAGE_TYPES:
        return None
    logger.info("New message received.")
    logger.debug(str(msg))
    files = _get_file_names(msg.data)
    if not files:
        logger.warning("No files found in the message, skipping it.")
        return None
    data = {"dataset": [{"uri": fname} for fname in files],
            MESSAGE_DATA_KEY: encode_message_data(msg.data)}
    return Message(msg.subject, "dataset", data)


def _get_file_names(mda):
    """Get the file names in the message data, in the same order of preference as `extract_filenames`."""
    for key in ("uri", "path", "uid"):
        files = list(gen_dict_extract(mda, key))
        if files:
            return files
    return []


def read_messages(message_file):
    """Read the messages from *message_file*, one message per line."""
    with open(message_file) as fd:
        return [Message(rawstr=line.strip("\n")) for line in fd if line.strip()]


def generate_messages(subscriber_config):
    """Subscribe to messages, and return a generator of them that stops when a SIGTERM is received.

    pytroll-runner iterates over the messages in a separate thread, so the
    signal handler is installed and the subscriber created here, in the main
    thread, before the generator is returned.
    """
    stop = threading.Event()

    def _signal_handler(signum, frame):
        logger.info(
            "Caught signal to stop processing new messages and to terminate Trollflow2.")
        stop.set()

    signal.signal(signal.SIGTERM, _signal_handler)
    sub = create_subscriber_from_dict_config(subscriber_config)
    return _receive_messages(sub, stop)


def _receive_messages(sub, stop):
    with closing(sub):
        for msg in sub.recv(timeout=1):
            if stop.is_set():
                break
            if msg is not None:
                yield msg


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
