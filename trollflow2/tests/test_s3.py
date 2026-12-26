"""Tests for the S3 support."""

import os
from unittest import mock

from trollflow2.job import Job
from trollflow2.plugins.s3 import uploader
from trollflow2.tests.utils import WORKERS, make_product_list

S3_LIST = """
area: euron1
output_dir: s3://bucket/data
staging_zone: /tmp/staging
s3_kwargs: {endpoint_url: "https://example.com"}
fname_pattern: "{productname}.{format}"
products:
  overview: {}
  airmass: {}
"""


def _job(tmp_path, text=""):
    product_list = make_product_list(text, base=S3_LIST, workers=WORKERS + """
  - fun: !!python/name:trollflow2.plugins.s3.uploader
""")
    job = Job(input_files=[], product_list=product_list)
    fmt = product_list.products["overview"].formats[0]
    fmt.filename = "s3://bucket/data/overview.tif"
    fmt.staged_filename = str(tmp_path / "overview.tif")
    with open(fmt.staged_filename, "w") as fid:
        fid.write("data")
    return job, fmt


def test_uploader(tmp_path):
    """Test uploading the staged files, and deleting them."""
    job, fmt = _job(tmp_path)
    staged = fmt.staged_filename
    with mock.patch("s3fs.S3FileSystem") as s3fs:
        uploader(job)
    s3fs.assert_called_once_with(endpoint_url="https://example.com")
    s3fs.return_value.put.assert_called_once_with(staged, "s3://bucket/data/overview.tif")
    assert not os.path.exists(staged)
    assert fmt.staged_filename is None


def test_uploader_keeps_the_files(tmp_path):
    """Test that the staged files can be kept."""
    job, fmt = _job(tmp_path, "delete_after_upload: false\n")
    staged = fmt.staged_filename
    with mock.patch("s3fs.S3FileSystem"):
        uploader(job)
    assert os.path.exists(staged)


def test_uploader_without_files(tmp_path):
    """Test that nothing is done when there is nothing to upload."""
    job, fmt = _job(tmp_path)
    fmt.staged_filename = None
    with mock.patch("s3fs.S3FileSystem") as s3fs:
        uploader(job)
    s3fs.assert_not_called()
