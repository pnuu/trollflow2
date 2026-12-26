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
"""The ``satpy_cli`` command: run a product list on a set of files.

For every file produced nominally, a line starting with
:data:`WRITTEN_FILE_PREFIX` is printed to stdout, so that pytroll-runner can
publish the files with ``output_files_log_regex: "Written output file : (.*)"``.
"""

import argparse
import logging
import sys
import time

from trollflow2.config import load_product_list
from trollflow2.job import Job, run_workers
from trollflow2.logging import read_log_config, setup_logging
from trollflow2.results import check_results
from trollflow2.schema import ProductListError

logger = logging.getLogger(__name__)
#: The prefix of the lines telling the files produced nominally
WRITTEN_FILE_PREFIX = "Written output file : "


def parse_args(args=None):
    """Parse the command line arguments."""
    parser = argparse.ArgumentParser(description="Run a Trollflow2 product list on the given files.")
    parser.add_argument("files", nargs="+", help="The files to process.")
    parser.add_argument("-p", "--product-list", required=True, help="The product list (YAML) to run.")
    parser.add_argument("-c", "--log-config", default=None, help="The log configuration (YAML) to use.")
    return parser.parse_args(args)


def main(args=None):
    """Run the product list on the files given on the command line.

    Returns:
        The exit code: 0 on success, including when the processing was
        stopped by a worker, 1 if the processing failed or a produced file is
        missing or empty, and 2 if the product list is invalid.
    """
    args = parse_args(args)
    setup_logging(read_log_config(args.log_config))
    try:
        product_list = load_product_list(args.product_list)
    except (ProductListError, OSError) as err:
        logger.error("%s", err)
        return 2

    start = time.monotonic()
    job = Job(input_files=args.files, product_list=product_list)
    try:
        run_workers(job)
    except Exception:
        logger.exception("Processing failed.")
        return 1
    nominal, failed = check_results(job.produced_files, product_list.get("s3_kwargs"))
    logger.info("Processing took %.1f seconds.", time.monotonic() - start)
    for filename in nominal:
        print(WRITTEN_FILE_PREFIX + filename, flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
