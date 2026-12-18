"""Tests for the CLI."""

import json
import os
from datetime import datetime
from unittest import mock

import pytest
from trollsift import compose

from trollflow2.cli import WRITTEN_FILE_PREFIX, cli, parse_args
from trollflow2.tests.test_launcher import pnuus_log_config

yaml_test_noop = """
area: euro4
areaname: euro4
output_dir: /mnt/output/
reader: seviri_l1b_hrit
fname_pattern:
  "{start_time:%Y%m%d_%H%M}_{platform_name}_{areaname}_{productname}.{format}"
formats:
  - format: tif
    writer: geotiff
products:
  overview:
    productname: overview
  airmass:
    productname: airmass
  natural_color:
    productname: natural_color
  night_fog:
    productname: night_fog

workers: []
"""

yaml_test_load_save = """
area: null
output_dir: {output_dir}
reader: satpy_cf_nc
fname_pattern:
  "{file_pattern}"
formats:
  - format: tif
    writer: geotiff
products:
  chanel_5: {{}}

workers:
  - fun: !!python/name:trollflow2.plugins.create_scene
  - fun: !!python/name:trollflow2.plugins.load_composites
  - fun: !!python/name:trollflow2.plugins.resample
  - fun: !!python/name:trollflow2.plugins.save_datasets
"""


@pytest.fixture
def product_list_filename(tmp_path):
    """Filename for a test product list, with contents."""
    product_list = "my_product_list.yaml"
    filename = os.fspath(tmp_path / product_list)
    with open(filename, "w") as fd:
        fd.write(yaml_test_noop)
    return filename


def test_arg_parsing():
    """Test parsing args."""
    product_list = "my_product_list.yaml"
    log_config = "my_log_config.yaml"
    files = ["file1", "file2"]
    res = parse_args(["-p", product_list, *files, "-c", log_config])
    assert res.product_list == product_list
    assert res.files == files
    assert res.log_config == log_config


def test_arg_parsing_fails_without_product_list():
    """Test args parsing fails without a product list."""
    log_config = "my_log_config.yaml"
    files = ["file1", "file2"]
    with pytest.raises(SystemExit):
        parse_args([*files, "-c", log_config])


def test_cli_logs_starting(tmp_path, caplog, empty_product_list):
    """Test that the cli logs satpy starting."""
    product_list = empty_product_list
    log_config = "my_log_config.yaml"
    log_config_filename = os.fspath(tmp_path / log_config)
    with open(log_config_filename, mode="w") as fd:
        fd.write(pnuus_log_config)
    files = ["file1", "file2"]
    with pytest.raises(IOError):
        cli(["-p", os.fspath(product_list), *files, "-c", log_config_filename])
    assert "Starting Satpy." in caplog.text


@pytest.fixture
def empty_product_list(tmp_path):
    """Create an empty product list."""
    product_list = "my_product_list.yaml"
    product_file = tmp_path / product_list
    with open(product_file, "w"):
        pass
    return product_file


def test_cli_raises_an_error_when_product_list_is_empty(tmp_path, caplog, empty_product_list):
    """Test that the cli raises an error when the product list is empty."""
    product_list = empty_product_list
    files = ["file1", "file2"]
    product_list_filename = os.fspath(tmp_path / product_list)
    with open(product_list_filename, "w"):
        pass
    with pytest.raises(IOError):
        cli(["-p", os.fspath(product_list), *files])
    assert "check YAML file" in caplog.text


def test_cli_starts_processing_when_files_are_provided(tmp_path, product_list_filename):
    """Test that the cli start processing when files are provided."""
    files = ["file1", "file2"]
    from trollflow2.launcher import process_files
    new_process = mock.Mock(wraps=process_files)
    mda = {"dish": "pizza"}
    with mock.patch("trollflow2.cli.process_files", new=new_process):
        exit_code = cli(["-p", os.fspath(product_list_filename), "-m", json.dumps(mda), *files])
    new_process.assert_called_once_with(files, mda, product_list_filename, mock.ANY)
    assert exit_code == 0


def test_cli_dask_profiler(product_list_filename, tmp_path):
    """Test that dask profiles are written."""
    from trollflow2.launcher import process_files
    new_process = mock.Mock(wraps=process_files)
    proffile = tmp_path / "dask-prof.html"
    with mock.patch("trollflow2.cli.process_files", new=new_process):
        cli(["-p", os.fspath(product_list_filename), "--dask-profiler",
             os.fspath(proffile), "--dask-resource-profiler", "0.1",
             "-m", json.dumps({"food": "soy"}), "aquafaba", "tempeh"])
    assert proffile.exists()


def test_full_chain_cli_is_creating_output_file(tmp_path):
    """Test that the full chain cli is creating an output file."""
    start_time = datetime(2022, 2, 2, 11, 22)
    end_time = datetime(2022, 2, 2, 11, 23)
    attrs = dict(start_time=start_time, platform_name="sat1", sensor="nose", end_time=end_time)

    data_filename = create_cf_data_file(attrs, tmp_path)

    product_list = "my_product_list.yaml"
    files = [data_filename]
    product_list_filename = os.fspath(tmp_path / product_list)
    output_file_pattern = "{start_time:%Y%m%d_%H%M}_{platform_name}_{product}.{format}"
    with open(product_list_filename, "w") as fd:
        fd.write(yaml_test_load_save.format(file_pattern=output_file_pattern,
                                            output_dir=tmp_path))
    cli(["-p", os.fspath(product_list_filename), "-m", json.dumps(attrs, default=datetime_encoder), *files])

    attrs.update({"product": "chanel_5", "format": "tif"})

    expected_filename = tmp_path / compose(output_file_pattern, attrs)

    assert os.path.exists(expected_filename)


def create_cf_data_file(attrs, tmp_path):
    """Create a data file for satpy to read."""
    import xarray as xr
    from satpy import Scene
    scn = Scene()

    scn["chanel_5"] = xr.DataArray([[0, 1, 2], [3, 4, 5]], dims=["y", "x"], attrs=attrs)

    data_filepattern = str(tmp_path / "{platform_name}-{sensor}-{start_time:%Y%m%d%H%M%S}-{end_time:%Y%m%d%H%M%S}.nc")

    scn.save_dataset("chanel_5", filename=data_filepattern, writer="cf")

    return compose(data_filepattern, attrs)


def datetime_encoder(obj):
    """Encode datetimes into iso format."""
    try:
        return obj.isoformat()
    except AttributeError:
        raise TypeError(repr(obj) + " is not JSON serializable")


def test_arg_parsing_mda_items():
    """Test parsing metadata items given as KEY=VALUE."""
    res = parse_args(["-p", "pl.yaml", "--mda", "orbit_number=12345", "--mda", "start_time=20220202T112200",
                      "--mda", "platform_name=NOAA-20", "--mda", 'pass="20"', "--mda", "area=a=b", "file1"])
    assert dict(res.mda) == {"orbit_number": 12345, "start_time": datetime(2022, 2, 2, 11, 22),
                             "platform_name": "NOAA-20", "pass": "20", "area": "a=b"}


@pytest.mark.parametrize("item", ["orbit_number", "=12345"])
def test_arg_parsing_bad_mda_items(item):
    """Test that metadata items without a key or a value are refused."""
    with pytest.raises(SystemExit):
        parse_args(["-p", "pl.yaml", "--mda", item, "file1"])


def test_cli_mda_items_override_metadata(product_list_filename):
    """Test that the metadata items override the JSON metadata."""
    with mock.patch("trollflow2.cli.process_files") as process_files:
        cli(["-p", product_list_filename, "-m", json.dumps({"platform_name": "sat1", "orbit_number": 1}),
             "--mda", "orbit_number=2", "file1"])
    process_files.assert_called_once_with(["file1"], {"platform_name": "sat1", "orbit_number": 2},
                                          product_list_filename, mock.ANY)


@pytest.mark.parametrize(("contents", "exit_code"), [("zucchini", 0), ("", 1), (None, 1)])
def test_cli_exit_code_tells_if_files_were_produced_nominally(tmp_path, product_list_filename, contents, exit_code):
    """Test that the exit code is non-zero when the produced files are empty or missing."""
    produced_file = tmp_path / "produced.tif"
    if contents is not None:
        produced_file.write_text(contents)

    def fake_process_files(files, mda, product_list, produced_files):
        produced_files.put(os.fspath(produced_file))

    with mock.patch("trollflow2.cli.process_files", new=fake_process_files):
        assert cli(["-p", product_list_filename, "file1"]) == exit_code


def test_cli_prints_the_files_produced_nominally(tmp_path, product_list_filename, capsys):
    """Test that the files produced nominally are printed, for pytroll-runner to find them."""
    good_file = tmp_path / "good.tif"
    good_file.write_text("zucchini")
    empty_file = tmp_path / "empty.tif"
    empty_file.write_text("")

    def fake_process_files(files, mda, product_list, produced_files):
        produced_files.put(os.fspath(good_file))
        produced_files.put(os.fspath(empty_file))

    with mock.patch("trollflow2.cli.process_files", new=fake_process_files):
        assert cli(["-p", product_list_filename, "file1"]) == 1
    assert capsys.readouterr().out.splitlines() == [WRITTEN_FILE_PREFIX + os.fspath(good_file)]


def test_cli_dumps_tracebacks_on_sigusr1(product_list_filename):
    """Test that the tracebacks are dumped when receiving SIGUSR1."""
    import signal
    with (mock.patch("trollflow2.cli.process_files"),
          mock.patch("trollflow2.cli.faulthandler.register") as register):
        cli(["-p", product_list_filename, "file1"])
    register.assert_called_once_with(signal.SIGUSR1, all_threads=True)


def test_pytroll_runner_publishes_the_produced_files(tmp_path):
    """Test running satpy_cli with pytroll-runner, which publishes the files satpy_cli reports."""
    import sys

    from posttroll.message import Message
    from posttroll.testing import patched_publisher
    from pytroll_runner import run_and_publish

    start_time = datetime(2022, 2, 2, 11, 22)
    attrs = dict(start_time=start_time, platform_name="sat1", sensor="nose", end_time=datetime(2022, 2, 2, 11, 23))
    data_filename = create_cf_data_file(attrs, tmp_path)
    output_file_pattern = "{start_time:%Y%m%d_%H%M}_{platform_name}_{orbit_number:05d}_{product}.{format}"
    product_list_filename = tmp_path / "product_list.yaml"
    product_list_filename.write_text(yaml_test_load_save.format(file_pattern=output_file_pattern,
                                                                output_dir=tmp_path))
    runner_config = tmp_path / "runner.yaml"
    runner_config.write_text(f"""
script:
  command: {sys.executable} -m trollflow2.cli -p {product_list_filename} --mda orbit_number={{orbit_number}}
subscriber_config: {{}}
publisher_config:
  output_files_log_regex: "{WRITTEN_FILE_PREFIX}(.*)"
  topic: /image/satproj
  static_metadata:
    area: satproj
  publisher_settings:
    nameservers: false
    port: 40000
""")
    # No platform name in the message, it's taken from the data
    msg = Message("/segment", "file", {"uri": data_filename, "uid": os.path.basename(data_filename),
                                       "orbit_number": 123})
    message_file = tmp_path / "messages.txt"
    message_file.write_text(str(msg) + "\n")

    with patched_publisher() as published:
        run_and_publish(runner_config, os.fspath(message_file))

    expected_filename = os.fspath(tmp_path / "20220202_1122_sat1_00123_chanel_5.tif")
    assert os.path.exists(expected_filename)
    assert len(published) == 1
    published_msg = Message(rawstr=published[0])
    assert published_msg.subject == "/image/satproj"
    assert published_msg.type == "file"
    assert published_msg.data["uri"] == expected_filename
    assert published_msg.data["orbit_number"] == 123
    assert published_msg.data["area"] == "satproj"
