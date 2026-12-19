#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright (c) 2019 Pytroll developers
#
# Author(s):
#
#   Martin Raspaud <martin.raspaud@smhi.se>
#   Panu Lahtinen <pnuu+git@iki.fi>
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
"""Test the launcher module."""

import datetime
import logging
import os
import queue
import time

import pytest
from yaml import YAMLError

try:
    from yaml import UnsafeLoader
except ImportError:
    from yaml import Loader as UnsafeLoader

from unittest import mock

from trollflow2.launcher import process_files
from trollflow2.tests.utils import TestCase

yaml_test_minimal = """
area: euro4
areaname: euro4
output_dir: &output_dir
  /mnt/output/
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

workers:
  - fun: !!python/name:trollflow2.plugins.create_scene
  - fun: !!python/name:trollflow2.plugins.load_composites
  - fun: !!python/name:trollflow2.plugins.resample
  - fun: !!python/name:trollflow2.plugins.save_datasets
"""


yaml_test_no_formats = """
area: euro4
output_dir: /mnt/output/
reader: seviri_l1b_hrit
fname_pattern: "{productname}.{format}"
products:
  overview:
    productname: overview
  airmass:
    productname: airmass
workers: []
"""


def _read_test_config(raw_string):
    from trollflow2.launcher import read_config
    return read_config(raw_string=raw_string, Loader=UnsafeLoader)


class TestCreateJob:
    """Test case for creating the job."""

    def test_create_job(self):
        """Test creating the job."""
        from trollflow2.launcher import create_job
        config = _read_test_config(yaml_test_minimal)
        mda = {"platform_name": "sat1"}
        produced_files = queue.Queue()

        job = create_job(("foo", "bar"), config, mda, produced_files)

        assert job == {"input_filenames": ["foo", "bar"], "input_mda": mda,
                       "product_list": config, "produced_files": produced_files}
        assert job["input_mda"] is not mda
        assert job["product_list"] is config

    def test_create_job_gives_every_product_its_own_formats(self):
        """Test that products inheriting `formats` from the root each get their own copy."""
        from trollflow2.launcher import create_job
        config = _read_test_config(yaml_test_minimal)

        job = create_job(["foo"], config, {}, queue.Queue())

        prods = job["product_list"]["product_list"]["areas"]["euro4"]["products"]
        for prod in prods.values():
            assert prod["formats"] == [{"format": "tif", "writer": "geotiff"}]
        assert prods["overview"]["formats"][0] is not prods["natural_color"]["formats"][0]
        prods["overview"]["formats"][0]["foo"] = "bar"
        assert "foo" not in prods["natural_color"]["formats"][0]

    def test_create_job_default_formats(self):
        """Test that products configuring no formats at all get the default one."""
        from trollflow2.dict_tools import DEFAULT_FORMATS
        from trollflow2.launcher import create_job
        config = _read_test_config(yaml_test_no_formats)

        job = create_job(["foo"], config, {}, queue.Queue())

        prods = job["product_list"]["product_list"]["areas"]["euro4"]["products"]
        assert prods["overview"]["formats"] == DEFAULT_FORMATS
        assert prods["airmass"]["formats"] == DEFAULT_FORMATS
        # each product owns its copy, and none of them is DEFAULT_FORMATS itself
        assert prods["overview"]["formats"][0] is not prods["airmass"]["formats"][0]
        assert prods["overview"]["formats"][0] is not DEFAULT_FORMATS[0]

    def test_create_job_product_formats_win_over_root(self):
        """Test that a product's `formats` overrides the one at the root."""
        from trollflow2.launcher import create_job
        config = _read_test_config(yaml_test_minimal)
        products = config["product_list"]["areas"]["euro4"]["products"]
        products["overview"]["formats"] = [{"format": "png", "writer": "simple_image"}]

        job = create_job(["foo"], config, {}, queue.Queue())

        prods = job["product_list"]["product_list"]["areas"]["euro4"]["products"]
        assert prods["overview"]["formats"] == [{"format": "png", "writer": "simple_image"}]
        assert prods["airmass"]["formats"] == [{"format": "tif", "writer": "geotiff"}]

    def test_filename_survives_a_second_pass_over_the_product_list(self):
        """Test that a filename stored while saving is still there on a later pass.

        `save_datasets` stores the name of each written file in the format
        config, and `add_overviews` reads it back on a later pass.  Products
        without an explicit `formats` used to get a throwaway default on every
        pass, so the filename was lost.
        """
        from trollflow2.dict_tools import plist_iter
        from trollflow2.launcher import create_job
        config = _read_test_config(yaml_test_no_formats)

        job = create_job(["foo"], config, {}, queue.Queue())

        # first pass, as save_datasets does
        for fmat, fmat_config in plist_iter(job["product_list"]["product_list"]):
            fmat_config["filename"] = f"/tmp/{fmat['product']}.{fmat['format']}"
        # second pass, as add_overviews does
        saved = [fmat["filename"] for fmat, _ in
                 plist_iter(job["product_list"]["product_list"])]

        assert sorted(saved) == ["/tmp/airmass.tif", "/tmp/overview.tif"]


pnuus_log_config = """
version: 1
formatters:
  fmt:
    format: "[%(asctime)s %(levelname)-8s %(name)s] %(message)s"
handlers:
  console:
    class: logging.StreamHandler
    formatter: fmt
    stream: ext://sys.stdout
loggers:
  "":
    level: WARNING
    handlers: [console]
  "trollflow2":
    level: INFO
"""


class TestExpand(TestCase):
    """Test expanding the product list."""

    def test_expand(self):
        """Test expanding the product list."""
        from trollflow2.launcher import expand
        inside = {"a": "b"}
        outside = {"c": inside, "d": inside}
        expanded = expand(outside)
        assert expanded["d"] is not expanded["c"]


class TestReadConfig:
    """Test reading the product list."""

    def test_product_list_is_converted_to_the_internal_structure(self):
        """Test that the shared settings, the area and the products end up where the workers look for them."""
        from trollflow2.launcher import read_config
        config = read_config(raw_string="""
area: euron1
reader: avhrr_l1b_aapp
output_dir: /data/out
products:
  overview:
    productname: overview_in_fname
workers:
  - fun: foo
dask_distributed:
  class: bar
crash_handlers:
  config: {}
  handlers: []
""")
        assert config == {
            "product_list": {"reader": "avhrr_l1b_aapp", "output_dir": "/data/out",
                             "areas": {"euron1": {"products": {"overview": {"productname": "overview_in_fname"}}}}},
            "workers": [{"fun": "foo"}],
            "dask_distributed": {"class": "bar"},
            "crash_handlers": {"config": {}, "handlers": []}}

    def test_settings_are_inherited_by_the_products(self):
        """Test that the settings at the root are found for the products, and can be overridden."""
        from trollflow2.dict_tools import plist_iter
        config = _read_test_config("""
area: euron1
output_dir: /data/out
fname_pattern: "{productname}.{format}"
formats: [{format: tif, writer: geotiff}]
products:
  overview: {productname: overview}
  ir108: {output_dir: /data/ir}
workers: []
""")
        fmats = {fmat["product"]: fmat for fmat, _ in plist_iter(config["product_list"])}
        assert fmats["overview"]["output_dir"] == "/data/out"
        assert fmats["overview"]["format"] == "tif"
        assert fmats["ir108"]["output_dir"] == "/data/ir"
        assert fmats["ir108"]["area"] == "euron1"

    def test_products_saved_together_are_tuples(self):
        """Test that the `!tuple` YAML tag works for products saved together."""
        config = _read_test_config("""
area: euron1
products:
  ("ct", "ctth"): {}
workers: []
""")
        assert ("ct", "ctth") in config["product_list"]["areas"]["euron1"]["products"]

    @pytest.mark.parametrize("null", ["null", "~", "Null", "NULL"])
    def test_null_area_is_named_none(self, null):
        """Test that every YAML spelling of the nameless area becomes "None"."""
        from trollflow2.launcher import read_config
        config = read_config(raw_string=f"""
area: {null}
products:
  overview:
    productname: overview
workers: []
""")
        assert list(config["product_list"]["areas"]) == ["None"]

    def test_values_containing_null_are_left_alone(self):
        """Test that "null:" inside a value is not rewritten."""
        from trollflow2.launcher import read_config
        config = read_config(raw_string="""
area: null
output_dir: "s3://bucket/null:staging/"
fname_pattern: "{platform_name}_null:{productname}.{format}"
products:
  overview:
    productname: overview
workers: []
""")
        product_list = config["product_list"]
        assert product_list["output_dir"] == "s3://bucket/null:staging/"
        assert product_list["fname_pattern"] == "{platform_name}_null:{productname}.{format}"

    def test_old_format_is_an_error(self):
        """Test that a product list in the old, multi-area format is refused with a pointer to migrating it."""
        from trollflow2.launcher import read_config
        with pytest.raises(ValueError, match="old format"):
            read_config(raw_string="""
product_list:
  areas:
    euron1:
      products: {overview: {productname: overview}}
workers: []
""")

    @pytest.mark.parametrize("missing", ["area", "products", "workers"])
    def test_missing_section_is_an_error(self, missing):
        """Test that the area, the products and the workers are required."""
        from trollflow2.launcher import read_config
        sections = {"area": "area: euron1", "products": "products: {overview: {}}", "workers": "workers: []"}
        raw_string = "\n".join(text for section, text in sections.items() if section != missing)
        with pytest.raises(ValueError, match=f"missing {missing}"):
            read_config(raw_string=raw_string)

    def test_several_areas_is_an_error(self):
        """Test that only one area can be configured."""
        from trollflow2.launcher import read_config
        with pytest.raises(ValueError, match="exactly one area"):
            read_config(raw_string="area: [euron1, germ]\nproducts: {overview: {}}\nworkers: []\n")


class TestProcess(TestCase):
    """Test the process_files function."""

    def setup_method(self):
        """Set up the test."""
        self.patcher = mock.patch.multiple("trollflow2.launcher",
                                           traceback=mock.DEFAULT,
                                           sendmail=mock.DEFAULT,
                                           expand=mock.DEFAULT,
                                           yaml=mock.DEFAULT,
                                           to_internal_config=mock.DEFAULT,
                                           create_job=mock.DEFAULT,
                                           open=mock.DEFAULT,
                                           get_dask_distributed_client=mock.DEFAULT)
        mocks = self.patcher.start()

        self.traceback = mocks["traceback"]
        self.sendmail = mocks["sendmail"]

        self.open = mocks["open"]
        fid = mock.MagicMock()
        fid.read.return_value = yaml_test_minimal
        self.open.return_value.__enter__.return_value = fid

        self.yaml = mocks["yaml"]
        # Is this necessary?
        self.yaml.YAMLError = YAMLError

        self.get_dask_distributed_client = mocks["get_dask_distributed_client"]
        # Make a client that has no `.close()` method (for coverage)
        self.client = mock.MagicMock()
        self.client.close.side_effect = AttributeError
        self.get_dask_distributed_client.return_value = self.client

        self.expand = mocks["expand"]
        self.fake_plugin = mock.MagicMock()
        # Return something resembling a config
        self.expand.return_value = {"workers": [{"fun": self.fake_plugin}]}

        self.create_job = mocks["create_job"]
        self.create_job.return_value = {"job1": dict([])}

        self.queue = mock.MagicMock()

        self.msg = mock.MagicMock()

    def teardown_method(self):
        """Tear down the test case."""
        self.patcher.stop()

    def test_plugin_is_stopped_after_processing(self):
        """Test plugin is stopped after processing."""
        self.fake_plugin.stop.assert_not_called()
        process_files([], self.msg.data, "prod_list", self.queue)
        self.fake_plugin.stop.assert_called_once()

    def test_product_list_is_opened(self):
        """Test product list is opened."""
        process_files([], self.msg.data, "prod_list", self.queue)
        self.open.assert_called_with("prod_list")

    def test_yaml_config_is_read_only_once(self):
        """Test that the yaml config is read only once."""
        process_files([], self.msg.data, "prod_list", self.queue)
        self.yaml.load.assert_called_once()

    def test_workers_config_is_passed_down(self):
        """Test that the workers config is used."""
        process_files([], self.msg.data, "prod_list", self.queue)
        self.create_job.assert_called_with([], {"workers": [{"fun": self.fake_plugin}]}, self.msg.data, self.queue)

    def test_plugin_is_used(self):
        """Test that the plugin is being used."""
        process_files([], self.msg.data, "prod_list", self.queue)
        self.fake_plugin.assert_called_with({"job1": {}})

    def test_abort_processing_skips_the_remaining_workers(self, caplog):
        """Test that the remaining workers are skipped after a worker aborts the processing."""
        from trollflow2.launcher import AbortProcessing
        self.fake_plugin.side_effect = AbortProcessing("Not enough coverage")
        second_plugin = mock.MagicMock()
        self.expand.return_value = {"workers": [{"fun": self.fake_plugin}, {"fun": second_plugin}]}
        process_files([], self.msg.data, "prod_list", self.queue)
        second_plugin.assert_not_called()
        assert "Not enough coverage" in caplog.text

    def test_dask_client_is_used(self):
        """Test that the dask client is used."""
        process_files([], self.msg.data, "prod_list", self.queue)
        self.get_dask_distributed_client.assert_called_once()

    def test_dask_client_is_closed(self):
        """Test that the dask client is closed."""
        process_files([], self.msg.data, "prod_list", self.queue)
        self.client.close.assert_called_once()

    def test_plugin_with_no_stop_work(self):
        """Test that plugins with no `stop` method (like regular functions) can be used."""
        self.fake_plugin.stop = mock.MagicMock(side_effect=AttributeError("boo"))
        process_files([], self.msg.data, "prod_list", self.queue)

    def test_error_propagation(self):
        """Test that errors are propagated."""
        self.fake_plugin.side_effect = KeyboardInterrupt
        with pytest.raises(KeyboardInterrupt):
            process_files([], self.msg.data, "prod_list", self.queue)

    def test_crash_handler_call(self):
        """Test crash hander call.

        This will raise KeyError as there are no configured workers in the config returned by expand().
        """
        self.traceback.format_exc.return_value = "baz"
        crash_handlers = {"crash_handlers": {"config": {"foo": "bar"},
                                             "handlers": [{"fun": self.sendmail}]}}
        self.expand.return_value = crash_handlers
        with pytest.raises(KeyError):
            process_files([], self.msg.data, "prod_list", self.queue)
        config = crash_handlers["crash_handlers"]["config"]
        self.sendmail.assert_called_once_with(config, "baz")

    def test_open_missing_file(self):
        """Test failure in open() due to a missing config file."""
        self.open.side_effect = IOError
        with pytest.raises(IOError):
            process_files([], self.msg.data, "prod_list", self.queue)

    def test_open_bad_yaml(self):
        """Test failure in yaml.load(), e.g. bad formatting."""
        self.open.side_effect = YAMLError
        with pytest.raises(YAMLError):
            process_files([], self.msg.data, "prod_list", self.queue)

    def test_timeout_in_running_job(self):
        """Test timeout in running job."""
        def wait(job):
            del job
            time.sleep(0.1)

        self.fake_plugin.side_effect = wait

        self.expand.return_value = {"workers": [{"fun": self.fake_plugin, "timeout": 0.05}]}
        with pytest.raises(TimeoutError, match="Timeout for .* expired "
                                               "after 0.1 seconds"):
            process_files([], self.msg.data, "prod_list", self.queue)
        # wait a little to ensure alarm is not raised later
        time.sleep(0.11)

    def test_timeout_is_reset_between_workers(self):
        """Test that a worker's timeout does not leak into the next worker."""
        calls = []

        def worker(job):
            if not calls:
                calls.append("fast")
            else:
                calls.append("slow")
                time.sleep(0.2)

        self.fake_plugin.side_effect = worker
        self.expand.return_value = {"workers": [
            {"fun": self.fake_plugin, "timeout": 0.05},
            {"fun": self.fake_plugin},
        ]}
        process_files([], self.msg.data, "prod_list", self.queue)
        assert calls == ["fast", "slow"]


def test_workers_initialized():
    """Test that the config loading works when workers are defined."""
    import os
    from tempfile import NamedTemporaryFile

    queue = mock.MagicMock()

    with NamedTemporaryFile(mode="w+t", delete=False) as tmp_file:
        fname = tmp_file.name
        tmp_file.write(yaml_test_minimal)
        tmp_file.close()

        try:
            with mock.patch("trollflow2.launcher.get_dask_distributed_client") as gdc:
                # `get_dask_distributed_client()` is called just after config reading, so if we get there loading worked
                gdc.side_effect = StopIteration
                try:
                    process_files([], {}, fname, queue)
                except StopIteration:
                    pass
        finally:
            os.remove(fname)


def _get_client_class(ncores_return_value=None):
    ncores = mock.MagicMock()
    if ncores_return_value:
        ncores.return_value = ncores_return_value
    else:
        ncores.return_value = {}
    client = mock.MagicMock(ncores=ncores)
    client_class = mock.MagicMock()
    client_class.return_value = client

    return client_class


def test_get_dask_distributed_client_no_config(caplog):
    """Test getting dask client."""
    from trollflow2.launcher import get_dask_distributed_client

    config = {}
    with caplog.at_level(logging.DEBUG):
        res = get_dask_distributed_client(config)
    assert "Distributed processing not configured" in caplog.text
    assert res is None


def test_get_dask_distributed_client_no_workers(caplog):
    """Test getting dask client."""
    from trollflow2.launcher import get_dask_distributed_client

    client_class = _get_client_class()
    # Config is valid, but no workers are available
    config = {"dask_distributed": {"class": client_class,
                                   "settings": {"foo": 1, "bar": 2}
                                   }
              }
    with caplog.at_level(logging.WARNING):
        res = get_dask_distributed_client(config)
    assert "No workers available, reverting to default scheduler" in caplog.text
    assert res is None
    ncores.assert_called_once()
    client.close.assert_called_once()


def test_get_dask_distributed_client_no_close(caplog):
    """Test getting dask client."""
    from trollflow2.launcher import get_dask_distributed_client

    client_class = _get_client_class()
    # Config is valid, but no workers are available
    config = {"dask_distributed": {"class": client_class,
                                   "settings": {"foo": 1, "bar": 2}
                                   }
              }
    # The scheduler had no workers, the client doesn't have `.close()`
    client_class.return_value.close.side_effect = AttributeError
    with caplog.at_level(logging.WARNING):
        res = get_dask_distributed_client(config)
    assert res is None


def test_get_dask_distributed_client_no_workers(caplog):
    """Test getting dask client."""
    from trollflow2.launcher import get_dask_distributed_client

    client_class = _get_client_class(ncores_return_value={"a": 1, "b": 1})
    config = {"dask_distributed": {"class": client_class,
                                   "settings": {"foo": 1, "bar": 2}
                                   }
              }
    # Config is valid, scheduler has workers
    with caplog.at_level(logging.DEBUG):
        res = get_dask_distributed_client(config)
    assert "Using dask distributed client" in caplog.text
    assert res is client_class.return_value
    client_class.return_value.ncores.assert_called_once()


def test_get_dask_distributed_client_no_connection(caplog):
    """Test getting dask client."""
    from trollflow2.launcher import get_dask_distributed_client

    client_class = _get_client_class()

    config = {"dask_distributed": {"class": client_class,
                                   "settings": {"foo": 1, "bar": 2}
                                   }
              }
    # Scheduler couldn't connect to workers
    client_class.side_effect = OSError
    with caplog.at_level(logging.ERROR):
        res = get_dask_distributed_client(config)
    assert "Scheduler not found, reverting to default scheduler" in caplog.text
    assert res is None
    client_class.return_value.ncores.assert_not_called()


class FakeQueue:
    """Face queue class."""

    def __init__(self, lo, hi, tmp_path, skip=None, write=True):
        """Initialize fake queue."""
        if skip is None:
            skip = []
        self._files = set()
        for i in range(lo, hi):
            f = os.path.join(tmp_path, f"file{i:d}")
            self._files.add(str(f))
            if i not in skip:
                if write:
                    with open(f, mode="wt") as fp:
                        fp.write("zucchini" * i)

    def get(self, block=None):
        """Get item from queue."""
        try:
            return self._files.pop()
        except KeyError:
            raise queue.Empty


def _run_check_results(start_time, produced_files, caplog):
    from trollflow2.launcher import check_results

    with caplog.at_level(logging.DEBUG):
        check_results(produced_files, start_time)
    return caplog.text


def test_check_results_empty_file(tmp_path, caplog):
    """Test functionality for check_results."""
    start_time = datetime.datetime(1900, 1, 1)
    produced_files = FakeQueue(0, 3, tmp_path)
    caplog_text = _run_check_results(start_time, produced_files, caplog)
    assert "Empty file detected" in caplog_text
    assert "files produced nominally" not in caplog_text


def test_check_results_missing_file(tmp_path, caplog):
    """Test functionality for check_results."""
    start_time = datetime.datetime(1900, 1, 1)
    produced_files = FakeQueue(5, 8, tmp_path, skip=[6])
    caplog_text = _run_check_results(start_time, produced_files, caplog)
    assert "Missing file" in caplog_text
    assert "files produced nominally" not in caplog_text


def test_check_results_nominal(tmp_path, caplog):
    """Test functionality for check_results."""
    start_time = datetime.datetime(1900, 1, 1)
    produced_files = FakeQueue(10, 13, tmp_path)
    with mock.patch("trollflow2.launcher.datetime") as dd:
        dd.now.return_value = datetime.datetime(1927, 5, 20, 0, 0)
        caplog_text = _run_check_results(start_time, produced_files, caplog)
    assert "All 3 files produced nominally in 10000 days" in caplog_text


def test_check_results_s3_nominally(tmp_path, caplog):
    """Test functionality for check_results."""
    start_time = datetime.datetime(1900, 1, 1)
    s3fs_mock = mock.MagicMock()
    with mock.patch.dict("sys.modules", {"s3fs": s3fs_mock}):
        produced_files = FakeQueue(0, 3, "s3://bucket-name", write=False)
        s3fs_mock.S3FileSystem.return_value.stat.return_value = {"size": 0}
        caplog_text = _run_check_results(
            start_time, produced_files, caplog)
        assert "Empty file detected" in caplog_text
        assert "files produced nominally" not in caplog_text


def test_check_results_s3_missing_file(tmp_path, caplog):
    """Test functionality for check_results."""
    start_time = datetime.datetime(1900, 1, 1)
    s3fs_mock = mock.MagicMock()
    with mock.patch.dict("sys.modules", {"s3fs": s3fs_mock}):
        produced_files = FakeQueue(5, 8, tmp_path, skip=[6])
        s3fs_mock.S3FileSystem.return_value.stat.side_effect = FileNotFoundError
        caplog_text = _run_check_results(
            start_time, produced_files, caplog)
        assert "Missing file" in caplog_text
        assert "files produced nominally" not in caplog_text


def test_check_results_s3_file_exists(tmp_path, caplog):
    """Test functionality for check_results."""
    start_time = datetime.datetime(1900, 1, 1)
    s3fs_mock = mock.MagicMock()
    with mock.patch.dict("sys.modules", {"s3fs": s3fs_mock}):
        from trollflow2.launcher import check_results
        produced_files = FakeQueue(10, 13, "s3://bucket-name/", write=False)
        check_results(produced_files, start_time)
        assert mock.call("s3://bucket-name/file10") in s3fs_mock.S3FileSystem.return_value.stat.mock_calls
        assert mock.call("s3://bucket-name/file11") in s3fs_mock.S3FileSystem.return_value.stat.mock_calls
        assert mock.call("s3://bucket-name/file12") in s3fs_mock.S3FileSystem.return_value.stat.mock_calls


def test_check_results_returns_the_nominal_files_and_error_status(tmp_path, caplog):
    """Test that check_results checks every file, and tells which were nominal and whether errors were detected."""
    from trollflow2.launcher import check_results

    start_time = datetime.datetime(1900, 1, 1)
    nominal_files, error_detected = check_results(FakeQueue(10, 13, tmp_path), start_time)
    assert sorted(os.path.basename(fname) for fname in nominal_files) == ["file10", "file11", "file12"]
    assert error_detected is False

    nominal_files, error_detected = check_results(FakeQueue(20, 24, tmp_path, skip=[21, 22]), start_time)
    assert sorted(os.path.basename(fname) for fname in nominal_files) == ["file20", "file23"]
    assert error_detected is True
    assert caplog.text.count("Missing file") == 2


def test_extract_filenames_from_a_collection():
    """Test that the file names are extracted from all the datasets of a collection."""
    from trollflow2.launcher import extract_filenames
    mda = {"collection": [{"dataset": [{"uri": "/data/file1"}, {"uri": "/data/file2"}]},
                          {"dataset": [{"uri": "/data/file3"}]}]}
    assert extract_filenames(mda) == ["/data/file1", "/data/file2", "/data/file3"]


def test_extract_filenames_with_a_filesystem():
    """Test that FSFiles are created from the paths when the message has a filesystem."""
    from trollflow2.launcher import extract_filenames
    filesystem = {"cls": "fsspec.implementations.local.LocalFileSystem", "protocol": "file", "args": []}
    mda = {"uri": "file:///data/file1", "uid": "file1", "path": "/data/file1", "filesystem": filesystem}
    files = extract_filenames(mda)
    assert len(files) == 1
    assert os.fspath(files[0]) == "/data/file1"


def _processed_job(formats, **settings):
    return {"input_mda": {"platform_name": "sat1", "dataset": [{"uri": "/data/file1"}]},
            "product_list": {"product_list": {**settings,
                                              "areas": {"euron1": {"areaname": "Europe",
                                                                   "products": {"overview": {"formats": formats}}}}}}}


def test_create_output_messages():
    """Test creating the messages about the produced files."""
    from trollflow2.launcher import create_output_messages
    formats = [{"format": "tif", "filename": "/out/overview.tif", "area_coverage_percent": 80.0,
                "extra_metadata": {"processing": "nrt"}},
               {"format": "png", "filename": "/out/overview.png"},
               {"format": "nc", "filename": "/out/overview.nc"}]
    job = _processed_job(formats, publish_topic="/image/{areaname}/{format}")
    messages = create_output_messages(job, ["/out/overview.tif", "/out/overview.png"])
    assert messages == [
        {"topic": "/image/Europe/tif", "type": "file",
         "data": {"platform_name": "sat1", "processing": "nrt", "uri": "/out/overview.tif", "uid": "overview.tif",
                  "product": "overview", "area": "euron1", "areaname": "Europe", "format": "tif",
                  "area_coverage_percent": 80.0}},
        {"topic": "/image/Europe/png", "type": "file",
         "data": {"platform_name": "sat1", "uri": "/out/overview.png", "uid": "overview.png",
                  "product": "overview", "area": "euron1", "areaname": "Europe", "format": "png"}}]


def test_create_output_messages_without_publish_topic():
    """Test that the topic is None without `publish_topic`, so that pytroll-runner uses its own."""
    from trollflow2.launcher import create_output_messages
    job = _processed_job([{"format": "tif", "filename": "s3://bucket/overview.tif"}])
    messages = create_output_messages(job, ["s3://bucket/overview.tif"])
    assert messages[0]["topic"] is None
    assert messages[0]["data"]["uri"] == "s3://bucket/overview.tif"


def test_create_output_messages_for_dispatching():
    """Test that dispatch messages are created for the dispatch items of the formats."""
    from trollflow2.launcher import create_output_messages
    formats = [{"format": "tif", "filename": "/out/overview.tif",
                "dispatch": [{"scheme": "ftp", "hostname": "ftp.example.com", "path": "/upload/{areaname}.{format}"}]}]
    job = _processed_job(formats, publish_topic="/image")
    file_message, dispatch_message = create_output_messages(job, ["/out/overview.tif"])
    assert dispatch_message == {"topic": "/image", "type": "dispatch",
                                "data": {"file_mda": file_message["data"], "source": "/out/overview.tif",
                                         "target": "ftp://ftp.example.com/upload/Europe.tif"}}
