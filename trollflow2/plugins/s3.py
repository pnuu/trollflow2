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
"""The S3 object storage support.

The products of a remote ``output_dir``, like ``s3://bucket/path``, are
written to the local ``staging_zone`` by ``save_datasets``, and uploaded by
the ``uploader`` worker. ``s3_kwargs`` are passed to
:class:`s3fs.S3FileSystem`, eg. ``endpoint_url`` and credentials.
"""

import logging
import os

from trollflow2.schema import ROOT, Setting, worker

logger = logging.getLogger(__name__)


def get_s3_filesystem(s3_kwargs=None):
    """Get the S3 filesystem, created with *s3_kwargs*."""
    from s3fs import S3FileSystem
    return S3FileSystem(**(s3_kwargs or {}))


def get_s3_file_size(uri, s3_kwargs=None):
    """Get the size of the S3 object *uri*."""
    return get_s3_filesystem(s3_kwargs).stat(uri)["size"]


@worker(settings={"delete_after_upload": Setting((bool,), frozenset({ROOT}))}, after=("save_datasets",))
def uploader(job):
    """Upload the products written to the staging zone to their S3 ``output_dir``.

    The local files are deleted after the upload, unless ``delete_after_upload`` is false.
    """
    product_list = job.product_list
    to_upload = [fmt for product in job.products.values() for fmt in product.formats if fmt.staged_filename]
    if not to_upload:
        return
    s3 = get_s3_filesystem(product_list.get("s3_kwargs"))
    delete = product_list.get("delete_after_upload", default=True)
    for fmt in to_upload:
        logger.info("Uploading %s to %s", fmt.staged_filename, fmt.filename)
        s3.put(fmt.staged_filename, fmt.filename)
        if delete:
            os.remove(fmt.staged_filename)
        fmt.staged_filename = None


__all__ = ["uploader"]
