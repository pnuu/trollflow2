"""Tests for checking the produced files."""

from unittest import mock

from trollflow2.results import check_results


def test_check_results(tmp_path, caplog):
    """Test that every file is checked, and every problem is logged."""
    good = tmp_path / "good.tif"
    good.write_text("data")
    empty = tmp_path / "empty.tif"
    empty.write_text("")
    missing = tmp_path / "missing.tif"
    also_good = tmp_path / "also_good.tif"
    also_good.write_text("data")
    files = [str(good), str(empty), str(missing), f"file://{also_good}", "ftp://server/file.tif"]
    nominal, failed = check_results(files)
    assert nominal == [str(good), f"file://{also_good}"]
    assert failed == [str(empty), str(missing), "ftp://server/file.tif"]
    assert f"Failed file {empty}: empty" in caplog.text
    assert f"Failed file {missing}: missing" in caplog.text
    assert "checking files on 'ftp' is not supported" in caplog.text
    assert "3 of 5 files failed." in caplog.text


def test_check_results_nominal(tmp_path, caplog):
    """Test checking nominal files."""
    good = tmp_path / "good.tif"
    good.write_text("data")
    assert check_results([str(good)]) == ([str(good)], [])
    assert "All 1 files produced nominally." in caplog.text


def test_check_results_s3():
    """Test checking files on S3, with the configured S3 options."""
    sizes = {"s3://bucket/good.tif": 10, "s3://bucket/empty.tif": 0}
    with mock.patch("s3fs.S3FileSystem") as s3fs:
        s3fs.return_value.stat.side_effect = lambda uri: {"size": sizes[uri]}
        nominal, failed = check_results(list(sizes), {"endpoint_url": "https://example.com"})
    assert nominal == ["s3://bucket/good.tif"]
    assert failed == ["s3://bucket/empty.tif"]
    s3fs.assert_called_with(endpoint_url="https://example.com")


def test_check_results_s3_errors_are_failures(caplog):
    """Test that errors when checking S3 files are reported as failed files, not crashes."""
    with mock.patch("s3fs.S3FileSystem") as s3fs:
        s3fs.return_value.stat.side_effect = PermissionError("access denied")
        assert check_results(["s3://bucket/file.tif"]) == ([], ["s3://bucket/file.tif"])
    assert "could not check the file: access denied" in caplog.text
