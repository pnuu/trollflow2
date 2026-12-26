"""Tests for the satpy_cli command."""

import os
import sys
from unittest import mock

import pytest

from trollflow2.cli import WRITTEN_FILE_PREFIX, main, parse_args
from trollflow2.tests.utils import product_list_text

CHAIN = """
area: euron1
reader: satpy_cf_nc
output_dir: {output_dir}
fname_pattern: "{{start_time:%Y%m%d_%H%M}}_{{platform_name}}_{{area}}_{{productname}}.{{format}}"
products:
  chanel_5: {{}}
  ("chanel_5", "chanel_6"): {{productname: both, formats: [{{format: nc}}]}}
"""


def _write_product_list(tmp_path, text="", base=None, workers=None):
    filename = tmp_path / "pl.yaml"
    kwargs = {"base": CHAIN.format(output_dir=tmp_path / "out")} if base is None else {"base": base}
    if workers is not None:
        kwargs["workers"] = workers
    filename.write_text(product_list_text(text, **kwargs))
    return str(filename)


def test_parse_args():
    """Test parsing the command line arguments."""
    args = parse_args(["-p", "pl.yaml", "-c", "log.yaml", "file1", "file2"])
    assert args.product_list == "pl.yaml"
    assert args.log_config == "log.yaml"
    assert args.files == ["file1", "file2"]


@pytest.mark.parametrize("args", [["file1"], ["-p", "pl.yaml"]])
def test_parse_args_needs_product_list_and_files(args):
    """Test that the product list and the files are required."""
    with pytest.raises(SystemExit):
        parse_args(args)


def test_full_chain(tmp_path, cf_file, capsys):
    """Test running the whole chain on a file, printing the produced files."""
    assert main(["-p", _write_product_list(tmp_path), cf_file]) == 0
    out = tmp_path / "out"
    expected = [str(out / "20220202_1122_sat1_euron1_chanel_5.tif"), str(out / "20220202_1122_sat1_euron1_both.nc")]
    assert all(os.path.getsize(filename) > 0 for filename in expected)
    assert capsys.readouterr().out.splitlines() == [WRITTEN_FILE_PREFIX + filename for filename in expected]


def test_invalid_product_list(tmp_path, caplog, capsys):
    """Test that an invalid product list is reported at startup."""
    assert main(["-p", _write_product_list(tmp_path, "resamplr: bilinear\n"), "file1"]) == 2
    assert "unknown setting 'resamplr' in the root. Did you mean 'resampler'?" in caplog.text
    assert capsys.readouterr().out == ""


def test_missing_product_list(tmp_path, caplog):
    """Test that a missing product list is reported."""
    assert main(["-p", str(tmp_path / "missing.yaml"), "file1"]) == 2
    assert "missing.yaml" in caplog.text


def test_failed_processing(tmp_path, caplog, capsys):
    """Test that the exit code is 1 when the processing fails."""
    product_list = _write_product_list(tmp_path)
    with mock.patch("trollflow2.cli.run_workers", side_effect=RuntimeError("boom")):
        assert main(["-p", product_list, "file1"]) == 1
    assert "Processing failed." in caplog.text
    assert "boom" in caplog.text
    assert capsys.readouterr().out == ""


def test_aborted_processing(tmp_path, capsys):
    """Test that the exit code is 0 when a worker stops the processing."""
    product_list = _write_product_list(tmp_path, "check_metadata: {sensor: [avhrr-3]}\n", workers="""
workers:
  - fun: !!python/name:trollflow2.plugins.create_scene
  - fun: !!python/name:trollflow2.plugins.check_metadata
  - fun: !!python/name:trollflow2.plugins.load_composites
  - fun: !!python/name:trollflow2.plugins.resample
  - fun: !!python/name:trollflow2.plugins.save_datasets
""")
    with mock.patch("trollflow2.plugins.core.Scene") as scene:
        scene.return_value.sensor_names = {"seviri"}
        assert main(["-p", product_list, "file1"]) == 0
    assert capsys.readouterr().out == ""


def test_failed_files(tmp_path, capsys):
    """Test that the exit code is 1 when a produced file is empty, and only the nominal files are printed."""
    good = tmp_path / "good.tif"
    good.write_text("data")
    empty = tmp_path / "empty.tif"
    empty.write_text("")

    def fake_run_workers(job):
        job.produced_files.extend([str(good), str(empty)])

    with mock.patch("trollflow2.cli.run_workers", new=fake_run_workers):
        assert main(["-p", _write_product_list(tmp_path), "file1"]) == 1
    assert capsys.readouterr().out.splitlines() == [WRITTEN_FILE_PREFIX + str(good)]


def test_pytroll_runner_publishes_the_produced_files(tmp_path, cf_file):
    """Test running satpy_cli with pytroll-runner, which publishes the files satpy_cli prints."""
    from posttroll.message import Message
    from posttroll.testing import patched_publisher
    from pytroll_runner import run_and_publish

    product_list = _write_product_list(tmp_path)
    runner_config = tmp_path / "runner.yaml"
    runner_config.write_text(f"""
script:
  command: {sys.executable} -m trollflow2.cli -p {product_list}
subscriber_config: {{}}
publisher_config:
  output_files_log_regex: "{WRITTEN_FILE_PREFIX}(.*)"
  topic: /image/euron1
  static_metadata:
    area: euron1
  publisher_settings:
    nameservers: false
    port: 40000
""")
    msg = Message("/segment", "file", {"uri": cf_file, "uid": os.path.basename(cf_file), "orbit_number": 123})
    message_file = tmp_path / "messages.txt"
    message_file.write_text(str(msg) + "\n")

    with patched_publisher() as published:
        run_and_publish(runner_config, str(message_file))

    assert len(published) == 1
    published_msg = Message.decode(published[0])
    assert published_msg.subject == "/image/euron1"
    assert published_msg.type == "dataset"
    assert [item["uri"] for item in published_msg.data["dataset"]] == [
        str(tmp_path / "out" / "20220202_1122_sat1_euron1_both.nc"),
        str(tmp_path / "out" / "20220202_1122_sat1_euron1_chanel_5.tif")]
    assert published_msg.data["orbit_number"] == 123
    assert published_msg.data["area"] == "euron1"
