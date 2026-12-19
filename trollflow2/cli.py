"""Trollflow2 command line interface.

Runs a product list on a set of files, or on the files of a Posttroll
message. To process incoming Posttroll messages and to publish the produced
files, run this with `pytroll-runner`, which gives the whole message on the
standard input and publishes the messages written on the lines starting
with `OUTPUT_MESSAGE_PREFIX`, see `examples/runner.yaml`.
"""

import argparse
import contextlib
import faulthandler
import io
import json
import logging
import signal
import sys
from datetime import datetime
from queue import Queue

import dask.diagnostics
import yaml
from posttroll.message import Message

from trollflow2.launcher import (check_results, create_output_messages,
                                 extract_filenames, process_files)
from trollflow2.logging import logging_on

logger = logging.getLogger(__name__)
# The prefix of the lines in the output with a message to publish about a file produced nominally
OUTPUT_MESSAGE_PREFIX = "Output message : "


def parse_args(args=None):
    """Parse commandline arguments."""
    parser = argparse.ArgumentParser(
        description='Launch trollflow2 processing with Satpy on the provides files then quit.')
    parser.add_argument("files", nargs='*',
                        help="Data files to run on",
                        type=str)
    parser.add_argument("-p", "--product-list",
                        help="The yaml file with the product list",
                        type=str,
                        required=True)
    parser.add_argument("--message",
                        help="File with the Posttroll message to process, or - to read it from the standard input, "
                             "as pytroll-runner gives it. The input files and the metadata are read from the "
                             "message, so no files can be given on the command line.",
                        type=str, required=False, default=None)
    parser.add_argument("-m", "--metadata",
                        help="Metadata (json) to pass on",
                        type=str, required=False, default="{}")
    parser.add_argument("--mda",
                        help="A metadata item to pass on, as KEY=VALUE. Can be given several times, and overrides "
                             "the items given with --metadata and in the message. The value is read as JSON if "
                             "possible, as a datetime if it is in ISO format, and as a string otherwise.",
                        type=_parse_mda_item, action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("-c", "--log-config",
                        help="Log config file (yaml) to use",
                        type=str, required=False, default=None)
    parser.add_argument("--dask-profiler",
                        help="Run dask profiler and visualize as bokeh plot, "
                             "write to file.",
                        type=str, required=False, default=None)
    parser.add_argument("--dask-resource-profiler",
                        help="Run dask resource profiler with indicated timestep in seconds. "
                             "Requires --dask-profiler.",
                        type=float, required=False, default=None)
    return parser.parse_args(args)


def cli(args=None):
    """Command line interface.

    Returns:
        The exit code: 0 if all the files were produced nominally, 1 otherwise.
    """
    args = parse_args(args)
    if args.message is not None and args.files:
        raise ValueError("Input files can't be given together with a message.")

    log_config = _read_log_config(args)
    _dump_tracebacks_on_sigusr1()
    files, mda = _get_files_and_metadata(args)

    with contextlib.ExitStack() as stack:
        stack.enter_context(logging_on(log_config))
        logger.info("Starting Satpy.")
        produced_files = Queue()
        profs = []
        if args.dask_profiler:
            profs.append(stack.enter_context(dask.diagnostics.Profiler()))
            if args.dask_resource_profiler:
                profs.append(stack.enter_context(dask.diagnostics.ResourceProfiler(dt=args.dask_resource_profiler)))
        start_time = datetime.now()
        job = process_files(files, mda, args.product_list, produced_files)
        nominal_files, error_detected = check_results(produced_files, start_time)
        messages = create_output_messages(job, nominal_files)
    for message in messages:
        print(OUTPUT_MESSAGE_PREFIX + json.dumps(message, default=_datetime_encoder), flush=True)
    if args.dask_profiler:
        dask.diagnostics.visualize(
            profs, show=False, save=True, filename=args.dask_profiler)
    return int(error_detected)


def _dump_tracebacks_on_sigusr1():
    """Dump the tracebacks of all the threads to stderr when receiving SIGUSR1."""
    # No SIGUSR1 on Windows, and no file descriptor when stderr is replaced, eg. in tests
    with contextlib.suppress(AttributeError, io.UnsupportedOperation):
        faulthandler.register(signal.SIGUSR1, all_threads=True)


def _get_files_and_metadata(args):
    """Get the input files and metadata from the parsed command line arguments."""
    if args.message is None:
        files, mda = args.files, {}
    else:
        msg = read_message(args.message)
        files, mda = extract_filenames(msg.data), msg.data
    mda.update(json.loads(args.metadata, object_hook=datetime_decoder))
    mda.update(args.mda)
    return files, mda


def read_message(fname):
    """Read a Posttroll message from the file *fname*, or from the standard input if *fname* is ``-``."""
    if fname == "-":
        rawstr = sys.stdin.read()
    else:
        with open(fname) as fd:
            rawstr = fd.read()
    return Message.from_string(rawstr.strip())


def _datetime_encoder(obj):
    """Encode datetimes into iso format."""
    try:
        return obj.isoformat()
    except AttributeError:
        raise TypeError(repr(obj) + " is not JSON serializable")


def _parse_mda_item(item):
    """Parse a KEY=VALUE metadata item."""
    key, sep, value = item.partition("=")
    if not key or not sep:
        raise argparse.ArgumentTypeError(f"Metadata items must be given as KEY=VALUE, got {item!r}.")
    try:
        value = json.loads(value)
    except ValueError:
        pass
    return key, datetime_decoder([value])[0]


def _read_log_config(args):
    """Read the config."""
    log_config = args.log_config
    if log_config is not None:
        with open(log_config) as fd:
            log_config = yaml.safe_load(fd.read())
    return log_config


def datetime_decoder(datetimes):
    """Decode datetimes to python objects."""
    if isinstance(datetimes, list):
        pairs = enumerate(datetimes)
    elif isinstance(datetimes, dict):
        pairs = datetimes.items()
    result = []
    for key, val in pairs:
        if isinstance(val, str):
            try:
                val = datetime.fromisoformat(val)
            except ValueError:
                pass
        elif isinstance(val, (dict, list)):
            val = datetime_decoder(val)
        result.append((key, val))
    if isinstance(datetimes, list):
        return [x[1] for x in result]
    elif isinstance(datetimes, dict):
        return dict(result)


if __name__ == "__main__":
    sys.exit(cli())
