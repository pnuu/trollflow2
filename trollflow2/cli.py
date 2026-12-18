"""Trollflow2 command line interface."""

import argparse
import base64
import contextlib
import faulthandler
import json
import logging
import signal
import sys
from datetime import datetime
from queue import Queue

import dask.diagnostics
import yaml

from trollflow2.launcher import check_results, extract_filenames, process_files
from trollflow2.logging import logging_on

logger = logging.getLogger(__name__)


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
    parser.add_argument("-m", "--metadata",
                        help="Metadata (json) to pass on",
                        type=str, required=False, default="{}")
    parser.add_argument("--message-data",
                        help="Data of the Posttroll message that triggered the processing, as base64 encoded JSON. "
                             "When given, the input files and the metadata are read from it, and the files given on "
                             "the command line are ignored. Used by satpy_launcher.py.",
                        type=str, required=False, default=None)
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
        process_files(files, mda, args.product_list, produced_files)
        error_detected = check_results(produced_files, start_time, 0)
    if args.dask_profiler:
        dask.diagnostics.visualize(
            profs, show=False, save=True, filename=args.dask_profiler)
    return int(error_detected)


def _dump_tracebacks_on_sigusr1():
    """Dump the tracebacks of all the threads to stderr when receiving SIGUSR1."""
    with contextlib.suppress(AttributeError):  # No SIGUSR1 on Windows
        faulthandler.register(signal.SIGUSR1, all_threads=True)


def _get_files_and_metadata(args):
    """Get the input files and metadata from the parsed command line arguments."""
    if args.message_data is None:
        return args.files, json.loads(args.metadata, object_hook=datetime_decoder)
    mda = decode_message_data(args.message_data)
    return extract_filenames(mda), mda


def encode_message_data(mda):
    """Encode message data so that it can be passed safely as a single command line argument."""
    as_json = json.dumps(mda, default=_datetime_encoder)
    return base64.urlsafe_b64encode(as_json.encode()).decode()


def decode_message_data(encoded):
    """Decode message data encoded with `encode_message_data`."""
    as_json = base64.urlsafe_b64decode(encoded.encode()).decode()
    return json.loads(as_json, object_hook=datetime_decoder)


def _datetime_encoder(obj):
    """Encode datetimes into iso format."""
    try:
        return obj.isoformat()
    except AttributeError:
        raise TypeError(repr(obj) + " is not JSON serializable")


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
