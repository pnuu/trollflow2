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
"""The worker saving the products."""

import logging
import os
import shutil
import tempfile
from urllib.parse import urlsplit

from satpy.writers.core.compute import compute_writer_results
from trollsift import compose

from trollflow2.plugins.core import create_data_query
from trollflow2.schema import REMOTE_SCHEMES, worker

logger = logging.getLogger(__name__)


def _check_save_config(config, worker_names):
    """Check that every format can be saved."""
    from trollflow2.config import _create_product_list
    product_list = _create_product_list(config)
    problems = set()
    for product in product_list.products.values():
        for fmt in product.formats:
            location = f"format {fmt.name!r} of product {product.name!r}"
            if product_list.get("fname_pattern", product, fmt) is None:
                problems.add(f"no 'fname_pattern' for {location}")
            if product_list.get_writer(product, fmt) is None:
                problems.add(f"no 'writer' for {location}, and no default writer for the format")
            scheme = urlsplit(product_list.get("output_dir", product, fmt, "")).scheme
            if scheme in REMOTE_SCHEMES:
                if product_list.get("staging_zone", product, fmt) is None:
                    problems.add(f"the remote 'output_dir' of {location} needs a 'staging_zone' to write to")
                if "uploader" not in worker_names:
                    problems.add(f"the remote 'output_dir' of {location} needs the uploader worker")
            elif scheme not in ("", "file"):
                problems.add(f"the 'output_dir' of {location} is on {scheme!r}, which is not supported")
    return sorted(problems)


@worker(after=("resample",), check=_check_save_config)
def save_datasets(job):
    """Save the products in all their formats, and compute them together.

    The file names are composed from ``output_dir`` and ``fname_pattern``,
    with the metadata of the job and ``area``, ``areaname``, ``product``,
    ``productname`` and ``format``. Products missing from the scene are
    skipped.

    With ``staging_zone``, the files are written to that directory first,
    and with ``use_tmp_file`` under a temporary name, and moved to their
    final name once all the files are computed. If saving fails, the staged
    files are removed. Files for a remote ``output_dir`` are left in the
    staging zone for the ``uploader`` worker.
    """
    product_list = job.product_list
    scn = job.resampled_scene
    results = []
    saved = []
    try:
        for product in job.products.values():
            queries = [create_data_query(name, product_list.get("resolution", product))
                       for name in product.dataset_names]
            missing = [name for name, query in zip(product.dataset_names, queries, strict=True) if query not in scn]
            if missing:
                logger.warning("Not saving %s, missing from the scene: %s", product.label, ", ".join(missing))
                continue
            for fmt in product.formats:
                final = compose_filename(job, product, fmt)
                staged = _get_staged_filename(product_list, product, fmt, final)
                saved.append((fmt, staged, final))
                results.append(_save(scn, queries, staged, product_list.get_writer(product, fmt),
                                     product_list.get("writer_kwargs", product, fmt, {})))
        compute_writer_results(results)
    except BaseException:
        _remove_staged_files(saved)
        raise
    for fmt, staged, final in saved:
        fmt.filename = final
        if _is_remote(final):
            fmt.staged_filename = staged
        elif staged != final:
            shutil.move(staged, final)
        job.produced_files.append(final)
        logger.info("Saved %s", final)


def _save(scn, queries, filename, writer, writer_kwargs):
    logger.debug("Saving %s to %s with %s", queries, filename, writer)
    if len(queries) == 1:
        return scn.save_dataset(queries[0], filename=filename, writer=writer, compute=False, **writer_kwargs)
    return scn.save_datasets(datasets=queries, filename=filename, writer=writer, compute=False, **writer_kwargs)


def compose_filename(job, product, fmt):
    """Compose the name of the file to save the format *fmt* of *product* to.

    The local output directory is created if needed.
    """
    product_list = job.product_list
    info = {**job.mda,
            "area": product_list.area_name,
            "areaname": product_list.get("areaname", default=product_list.area_name),
            "product": product.label,
            "productname": product_list.get("productname", product, fmt, product.label),
            "format": fmt.name}
    directory = compose(product_list.get("output_dir", product, fmt, ""), info)
    filename = compose(product_list.get("fname_pattern", product, fmt), info)
    if directory and not _is_remote(directory):
        os.makedirs(directory, exist_ok=True)
    return _join(directory, filename)


def _join(directory, filename):
    if not directory:
        return filename
    if _is_remote(directory):
        return directory.rstrip("/") + "/" + filename
    return os.path.join(directory, filename)


def _is_remote(filename):
    return urlsplit(filename).scheme in REMOTE_SCHEMES


def _get_staged_filename(product_list, product, fmt, final):
    """Get the local file to write to before moving or uploading it to *final*."""
    staging_zone = product_list.get("staging_zone", product, fmt)
    if staging_zone:
        os.makedirs(staging_zone, exist_ok=True)
    if product_list.get("use_tmp_file", product, fmt, False):
        directory = staging_zone or os.path.dirname(final) or "."
        # The file is created, so the name stays reserved until the writer overwrites it
        fd, filename = tempfile.mkstemp(dir=directory, prefix=f"tmp{os.getpid()}_",
                                        suffix=os.path.splitext(final)[1])
        os.close(fd)
        return filename
    if staging_zone:
        return os.path.join(staging_zone, os.path.basename(final))
    return final


def _remove_staged_files(saved):
    for _fmt, staged, final in saved:
        if staged != final and os.path.exists(staged):
            logger.debug("Removing %s", staged)
            os.remove(staged)


__all__ = ["save_datasets"]
