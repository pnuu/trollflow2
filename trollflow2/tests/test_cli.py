"""Tests for the CLI."""

import io
import json
import os
import subprocess
import sys
from datetime import datetime
from unittest import mock

import pytest
from posttroll.message import Message
from trollsift import compose

from trollflow2.cli import OUTPUT_MESSAGE_PREFIX, cli, parse_args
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
    with mock.patch("trollflow2.cli.process_files", return_value=_job_with_files([])) as process_files:
        cli(["-p", product_list_filename, "-m", json.dumps({"platform_name": "sat1", "orbit_number": 1}),
             "--mda", "orbit_number=2", "file1"])
    process_files.assert_called_once_with(["file1"], {"platform_name": "sat1", "orbit_number": 2},
                                          product_list_filename, mock.ANY)


def _job_with_files(filenames, **input_mda):
    """Create a processed job, with a product saved to each of *filenames*."""
    products = {f"product{i}": {"productname": f"name{i}",
                                "formats": [{"format": "tif", "writer": "geotiff", "filename": filename}]}
                for i, filename in enumerate(filenames)}
    return {"input_mda": input_mda,
            "product_list": {"product_list": {"publish_topic": "/image/{area}/{productname}",
                                              "areas": {"euro4": {"products": products}}}}}


@pytest.mark.parametrize(("contents", "exit_code"), [("zucchini", 0), ("", 1), (None, 1)])
def test_cli_exit_code_tells_if_files_were_produced_nominally(tmp_path, product_list_filename, contents, exit_code):
    """Test that the exit code is non-zero when the produced files are empty or missing."""
    produced_file = tmp_path / "produced.tif"
    if contents is not None:
        produced_file.write_text(contents)

    def fake_process_files(files, mda, product_list, produced_files):
        produced_files.put(os.fspath(produced_file))
        return _job_with_files([os.fspath(produced_file)])

    with mock.patch("trollflow2.cli.process_files", new=fake_process_files):
        assert cli(["-p", product_list_filename, "file1"]) == exit_code


def test_cli_prints_messages_about_the_files_produced_nominally(tmp_path, product_list_filename, capsys):
    """Test that messages about the files produced nominally are printed, for pytroll-runner to publish them."""
    good_file = tmp_path / "good.tif"
    good_file.write_text("zucchini")
    empty_file = tmp_path / "empty.tif"
    empty_file.write_text("")
    start_time = datetime(2022, 2, 2, 11, 22)

    def fake_process_files(files, mda, product_list, produced_files):
        produced_files.put(os.fspath(good_file))
        produced_files.put(os.fspath(empty_file))
        return _job_with_files([os.fspath(good_file), os.fspath(empty_file)], start_time=start_time)

    with mock.patch("trollflow2.cli.process_files", new=fake_process_files):
        assert cli(["-p", product_list_filename, "file1"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(OUTPUT_MESSAGE_PREFIX)
    message = json.loads(lines[0].removeprefix(OUTPUT_MESSAGE_PREFIX))
    assert message == {"topic": "/image/euro4/name0", "type": "file",
                       "data": {"uri": os.fspath(good_file), "uid": "good.tif", "product": "product0",
                                "productname": "name0", "area": "euro4", "format": "tif",
                                "start_time": start_time.isoformat()}}


def test_cli_uses_files_and_metadata_from_message_on_stdin(product_list_filename, monkeypatch):
    """Test that the files and the metadata are taken from the message given on stdin, also collections."""
    mda = {"platform_name": "sat1", "start_time": datetime(2022, 2, 2, 11, 22),
           "collection": [{"dataset": [{"uri": "/data/file1"}]}, {"dataset": [{"uri": "/data/file2"}]}]}
    monkeypatch.setattr("sys.stdin", io.StringIO(str(Message("/topic", "collection", mda)) + "\n"))
    with mock.patch("trollflow2.cli.process_files", return_value=_job_with_files([])) as process_files:
        cli(["-p", product_list_filename, "--message", "-", "--mda", "platform_name=sat2"])
    process_files.assert_called_once_with(["/data/file1", "/data/file2"], {**mda, "platform_name": "sat2"},
                                          product_list_filename, mock.ANY)


def test_cli_uses_files_and_metadata_from_message_file(product_list_filename, tmp_path):
    """Test that the files and the metadata are taken from a message file."""
    mda = {"uri": "/data/file1", "uid": "file1", "orbit_number": 12345}
    message_file = tmp_path / "message.txt"
    message_file.write_text(str(Message("/topic", "file", mda)))
    with mock.patch("trollflow2.cli.process_files", return_value=_job_with_files([])) as process_files:
        cli(["-p", product_list_filename, "--message", os.fspath(message_file)])
    process_files.assert_called_once_with(["/data/file1"], mda, product_list_filename, mock.ANY)


def test_cli_refuses_files_with_a_message(product_list_filename):
    """Test that input files can't be given together with a message."""
    with pytest.raises(ValueError, match="together with a message"):
        cli(["-p", product_list_filename, "--message", "-", "/data/file1"])


def test_cli_creates_fsspec_files_from_message(product_list_filename, monkeypatch):
    """Test that the input files are opened with fsspec when the message has a filesystem."""
    filesystem = {"cls": "fsspec.implementations.local.LocalFileSystem", "protocol": "file", "args": []}
    mda = {"dataset": [{"uri": "file:///data/file1", "uid": "file1", "path": "/data/file1",
                        "filesystem": filesystem}]}
    monkeypatch.setattr("sys.stdin", io.StringIO(str(Message("/topic", "dataset", mda))))
    with mock.patch("trollflow2.cli.process_files", return_value=_job_with_files([])) as process_files:
        cli(["-p", product_list_filename, "--message", "-"])
    files = process_files.call_args[0][0]
    assert len(files) == 1
    assert not isinstance(files[0], str)
    assert os.fspath(files[0]) == "/data/file1"


def test_cli_dumps_tracebacks_on_sigusr1(product_list_filename):
    """Test that the tracebacks are dumped when receiving SIGUSR1."""
    import signal
    with (mock.patch("trollflow2.cli.process_files", return_value=_job_with_files([])),
          mock.patch("trollflow2.cli.faulthandler.register") as register):
        cli(["-p", product_list_filename, "file1"])
    register.assert_called_once_with(signal.SIGUSR1, all_threads=True)


def test_satpy_cli_processes_the_message_from_stdin(tmp_path):
    """Test running satpy_cli on a message on stdin, as pytroll-runner does, and reading the messages it prints."""
    start_time = datetime(2022, 2, 2, 11, 22)
    attrs = dict(start_time=start_time, platform_name="sat1", sensor="nose", end_time=datetime(2022, 2, 2, 11, 23))
    data_filename = create_cf_data_file(attrs, tmp_path)
    output_file_pattern = "{start_time:%Y%m%d_%H%M}_{platform_name}_{orbit_number:05d}_{product}.{format}"
    product_list_filename = tmp_path / "product_list.yaml"
    product_list_filename.write_text(
        yaml_test_load_save.format(file_pattern=output_file_pattern, output_dir=tmp_path) +
        'publish_topic: "/image/{platform_name}/{product}"\n')
    # No platform name in the message, it's taken from the data
    msg = Message("/segment", "file", {"uri": data_filename, "uid": os.path.basename(data_filename),
                                       "orbit_number": 123})

    proc = subprocess.run([sys.executable, "-m", "trollflow2.cli", "-p", os.fspath(product_list_filename),  # noqa: S603
                           "--message", "-"],
                          input=str(msg), text=True, capture_output=True, check=False)

    assert proc.returncode == 0, proc.stderr
    expected_filename = os.fspath(tmp_path / "20220202_1122_sat1_00123_chanel_5.tif")
    assert os.path.exists(expected_filename)
    lines = [line for line in proc.stdout.splitlines() if line.startswith(OUTPUT_MESSAGE_PREFIX)]
    assert len(lines) == 1
    message = json.loads(lines[0].removeprefix(OUTPUT_MESSAGE_PREFIX))
    assert message["topic"] == "/image/sat1/chanel_5"
    assert message["type"] == "file"
    assert message["data"]["uri"] == expected_filename
    assert message["data"]["orbit_number"] == 123
    assert message["data"]["platform_name"] == "sat1"
    assert message["data"]["area"] == "None"
