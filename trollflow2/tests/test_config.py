"""Tests for reading and validating the product list."""

import pytest
import yaml

from trollflow2 import plugins
from trollflow2.config import DEFAULT_FORMATS, ProductListLoader, load_product_list, read_product_list
from trollflow2.schema import ProductListError
from trollflow2.tests.utils import WORKERS, make_product_list, product_list_text

FULL = """
area: euron1
reader: avhrr_l1b_aapp
output_dir: /data/out
fname_pattern: "{start_time:%Y%m%d_%H%M}_{platform_name}_{area}_{productname}.{format}"
resampler: nearest
resample_kwargs: {radius_of_influence: 5000}
formats: [{format: tif, writer: geotiff}]
products:
  overview: {}
  ("1", "2"): {productname: visible, formats: [{format: nc, writer: cf}]}
  ir_108:
    resolution: 1000
    output_dir: /data/ir
    writer_kwargs: {fill_value: 0}
    formats:
      - format: tif
        fname_pattern: "ir.tif"
      - format: png
"""


def test_read_product_list():
    """Test reading a product list."""
    product_list = make_product_list(base=FULL)
    assert product_list.area == "euron1"
    assert list(product_list.products) == ["overview", ("1", "2"), "ir_108"]
    assert [wrk["fun"] for wrk in product_list.workers] == [
        plugins.create_scene, plugins.load_composites, plugins.resample, plugins.save_datasets]
    visible = product_list.products[("1", "2")]
    assert visible.dataset_names == ("1", "2")
    assert visible.label == "1_2"
    assert [fmt.name for fmt in visible.formats] == ["nc"]


def test_hierarchical_lookup():
    """Test that the settings are looked up from the format, then the product, then the root."""
    product_list = make_product_list(base=FULL)
    overview = product_list.products["overview"]
    ir_108 = product_list.products["ir_108"]
    tif, png = ir_108.formats
    assert product_list.get("output_dir", overview, overview.formats[0]) == "/data/out"
    assert product_list.get("output_dir", ir_108, tif) == "/data/ir"
    assert product_list.get("fname_pattern", ir_108, tif) == "ir.tif"
    assert product_list.get("fname_pattern", ir_108, png).startswith("{start_time")
    assert product_list.get("resolution", ir_108) == 1000
    assert product_list.get("resolution", overview) is None
    assert product_list.get("resolution", overview, default=42) == 42


def test_default_writers():
    """Test that the formats without a writer get the default writer of the format, or the configured one."""
    product_list = make_product_list(base=FULL)
    ir_108 = product_list.products["ir_108"]
    assert [product_list.get_writer(ir_108, fmt) for fmt in ir_108.formats] == ["geotiff", "simple_image"]
    product_list = make_product_list("writer: ninjogeotiff\n")
    overview = product_list.products["overview"]
    assert product_list.get_writer(overview, overview.formats[0]) == "ninjogeotiff"


def test_every_product_has_formats_of_its_own():
    """Test that the products don't share the formats, even the default ones or aliased ones."""
    product_list = make_product_list(base="""
    area: euron1
    output_dir: /data/out
    fname_pattern: "{productname}.{format}"
    products:
      overview: {formats: &formats [{format: tif}]}
      airmass: {formats: *formats}
      natural_color: {}
      night_fog: {}
    """)
    formats = [product.formats[0] for product in product_list.products.values()]
    assert len({id(fmt) for fmt in formats}) == 4
    assert len({id(fmt.settings) for fmt in formats}) == 4
    assert product_list.products["natural_color"].formats[0].settings == DEFAULT_FORMATS[0]
    formats[0].filename = "overview.tif"
    assert formats[1].filename is None


def test_aliases_are_copied():
    """Test that aliased settings don't share objects."""
    product_list = make_product_list(base="""
    area: euron1
    output_dir: /data/out
    fname_pattern: "{productname}.{format}"
    writer_kwargs: &kwargs {fill_value: 0}
    products:
      overview: {writer_kwargs: *kwargs}
    """)
    product_list.settings["writer_kwargs"]["fill_value"] = 255
    assert product_list.products["overview"].settings["writer_kwargs"]["fill_value"] == 0


def test_satellite_projection():
    """Test that a null area is satellite projection."""
    product_list = make_product_list(base="""
    area: null
    output_dir: /data/out
    fname_pattern: "{area}_{productname}.{format}"
    products:
      "null:": {}
    """)
    assert product_list.area is None
    assert product_list.area_name == "None"
    assert list(product_list.products) == ["null:"]


@pytest.mark.parametrize(("text", "expected"), [
    ("(1, 2)", (1, 2)),
    ('("1", "2")', ("1", "2")),
    ("(chl_nn, chl_oc4me,)", ("chl_nn", "chl_oc4me")),
    ("'(not a tuple)'", "(not a tuple)"),
    ("foo (a, b) bar", "foo (a, b) bar"),
])
def test_tuples(text, expected):
    """Test reading tuples."""
    value = yaml.load(f"key: {text}", Loader=ProductListLoader)["key"]  # noqa: S506
    if isinstance(expected, tuple):
        expected = tuple(str(item) for item in expected)
    assert value == expected


def test_tuples_are_only_read_by_the_product_list_loader():
    """Test that loading YAML elsewhere is not affected."""
    assert yaml.load("key: (1, 2)", Loader=yaml.UnsafeLoader)["key"] == "(1, 2)"  # noqa: S506


def test_load_product_list(tmp_path):
    """Test loading a product list from a file."""
    filename = tmp_path / "pl.yaml"
    filename.write_text(product_list_text())
    assert list(load_product_list(filename).products) == ["overview"]


def _problems(text):
    with pytest.raises(ProductListError) as err:
        read_product_list(text)
    return err.value.problems


def test_old_format_is_refused():
    """Test that product lists in the old format are refused."""
    problems = _problems("product_list:\n  areas:\n    euron1:\n      products: {}\n" + WORKERS)
    assert len(problems) == 1
    assert "old format" in problems[0]


@pytest.mark.parametrize("text", ["", "- 1\n- 2\n", "a: [\n"])
def test_not_a_product_list(text):
    """Test that other YAML is refused."""
    assert _problems(text)


def test_missing_sections():
    """Test that the area, the products and the workers are required."""
    assert _problems("output_dir: /data\n") == ["'area' is missing", "'products' is missing", "'workers' is missing"]


@pytest.mark.parametrize(("text", "expected"), [
    ("resamplr: bilinear\n", "unknown setting 'resamplr' in the root. Did you mean 'resampler'?"),
    ("radius_of_influence: 5000\n", "'radius_of_influence' in the root is not a setting any more. Give the "
                                    "resampler options in 'resample_kwargs'."),
    ("min_coverage: 20\n", "'min_coverage' in the root is a setting of the covers worker, which is not in the "
                           "workers"),
    ("productname: overview\n", "'productname' in the root is only allowed in: format, product"),
    ("use_tmp_file: 'yes'\n", "'use_tmp_file' in the root must be bool, got 'yes'"),
    ("resolution: true\n", "'resolution' in the root must be int or float, got True"),
    ("formats: []\n", "'formats' in the root: there are no formats"),
    ("formats: [{writer: geotiff}]\n", "'formats' in the root: format 0 has no 'format'"),
    ("formats: [{format: tif, publish_topic: /a}]\n",
     "'publish_topic' in root format 0 is not a setting any more. Configure the topic in the 'publisher_config' of "
     "pytroll-runner."),
])
def test_invalid_settings(text, expected):
    """Test that invalid settings are refused."""
    assert _problems(product_list_text(text)) == [expected]


def test_invalid_product_settings():
    """Test that the settings of the products and the formats are validated."""
    problems = _problems(product_list_text(base="""
    area: euron1
    output_dir: /data/out
    fname_pattern: "{productname}.{format}"
    products:
      overview:
        reader: avhrr_l1b_aapp
        formats:
          - format: tif
            areaname: europe
      airmass: 12
    """))
    assert problems == ["'reader' in product 'overview' is only allowed in: root",
                        "'areaname' in format 0 of product 'overview' is only allowed in: root",
                        "product 'airmass' must be a mapping"]


def test_all_problems_are_reported():
    """Test that all the problems are reported at once."""
    problems = _problems(product_list_text("resamplr: bilinear\nmin_sunlight_coverage: 10\narea_name: europe\n"))
    assert len(problems) == 3


def test_area_must_be_single():
    """Test that only a single area is accepted."""
    problems = _problems(product_list_text(base="""
    area: [euron1, euro4]
    products:
      overview: {}
    """))
    assert problems == ["'area' must be the name of a single area, or null, got ['euron1', 'euro4']"]


@pytest.mark.parametrize(("workers", "expected"), [
    ("workers: []\n", "'workers' must be a non-empty list"),
    ("workers:\n  - fun: 42\n", "worker 0 must be a mapping with a callable 'fun'"),
    ("workers:\n  - fun: !!python/name:trollflow2.plugins.create_scene\n    timeout: 300\n",
     "worker create_scene: got an unexpected keyword argument 'timeout'"),
    ("workers:\n  - fun: !!python/name:trollflow2.plugins.load_composites\n",
     "worker load_composites has to be after create_scene"),
])
def test_invalid_workers(workers, expected):
    """Test that invalid workers are refused."""
    assert _problems(product_list_text(workers=workers)) == [expected]


def test_worker_kwargs_are_checked_against_the_signature():
    """Test that the keyword arguments of custom workers are checked."""
    text = product_list_text(workers="""
    workers:
      - fun: !!python/name:trollflow2.tests.test_config.custom_worker
        factor: 2
    """)
    assert read_product_list(text).workers[0]["factor"] == 2
    assert _problems(text.replace("factor", "fctor")) == [
        "worker custom_worker: got an unexpected keyword argument 'fctor'"]


def custom_worker(job, factor=1):
    """A custom worker for the tests."""


def test_save_settings_are_checked():
    """Test that every format can be saved."""
    problems = _problems(product_list_text(base="""
    area: euron1
    products:
      overview: {formats: [{format: tif}, {format: jp2}]}
      airmass: {output_dir: "ftp://server/data", fname_pattern: "a.tif"}
    """))
    assert problems == [
        "no 'fname_pattern' for format 'jp2' of product 'overview'",
        "no 'fname_pattern' for format 'tif' of product 'overview'",
        "no 'writer' for format 'jp2' of product 'overview', and no default writer for the format",
        "the 'output_dir' of format 'tif' of product 'airmass' is on 'ftp', which is not supported"]


def test_remote_output_needs_staging_and_uploader():
    """Test that a remote output directory needs a staging zone and the uploader."""
    problems = _problems(product_list_text("output_dir: s3://bucket/data\n"))
    assert problems == [
        "the remote 'output_dir' of format 'tif' of product 'overview' needs a 'staging_zone' to write to",
        "the remote 'output_dir' of format 'tif' of product 'overview' needs the uploader worker"]
    text = product_list_text("output_dir: s3://bucket/data\nstaging_zone: /tmp/staging\n", workers=WORKERS + """
  - fun: !!python/name:trollflow2.plugins.s3.uploader
""")
    assert read_product_list(text).settings["output_dir"] == "s3://bucket/data"


@pytest.mark.parametrize(("text", "expected"), [
    ("use_coarsest_area: true\n", ["'use_coarsest_area' can only be used with 'area: null'"]),
])
def test_resample_settings_are_checked(text, expected):
    """Test that the resampling settings are checked."""
    assert _problems(product_list_text(text)) == expected


def test_coarsest_and_finest_area_are_exclusive():
    """Test that only one of the coarsest and the finest area can be used."""
    problems = _problems(product_list_text("use_coarsest_area: true\nuse_finest_area: true\n").replace(
        "area: euron1", "area: null"))
    assert problems == ["only one of 'use_coarsest_area' and 'use_finest_area' can be used"]
