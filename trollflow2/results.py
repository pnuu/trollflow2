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
"""Checking the produced files."""

import logging
import os
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)


def check_results(filenames, s3_kwargs=None):
    """Check that the files *filenames* exist and are not empty.

    Every file is checked, and every problem is logged.

    Returns:
        The files produced nominally, and the files that failed.
    """
    nominal, failed = [], []
    for filename in filenames:
        try:
            problem = _check_file(filename, s3_kwargs or {})
        except Exception as err:
            problem = f"could not check the file: {err}"
        if problem is None:
            nominal.append(filename)
        else:
            logger.error("Failed file %s: %s", filename, problem)
            failed.append(filename)
    if failed:
        logger.error("%d of %d files failed.", len(failed), len(filenames))
    else:
        logger.info("All %d files produced nominally.", len(nominal))
    return nominal, failed


def _check_file(filename, s3_kwargs):
    """Check the file *filename*, returning the problem, or None if there is none."""
    scheme = urlsplit(filename).scheme
    if scheme in ("", "file"):
        path = urlsplit(filename).path if scheme else filename
        if not os.path.exists(path):
            return "missing"
        size = os.path.getsize(path)
    elif scheme == "s3":
        from trollflow2.plugins.s3 import get_s3_file_size
        size = get_s3_file_size(filename, s3_kwargs)
    else:
        return f"checking files on {scheme!r} is not supported"
    return "empty" if size == 0 else None
