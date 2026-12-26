"""Tests for the filter workers."""

import datetime as dt
from unittest import mock

import numpy as np
import pytest

from trollflow2.job import AbortProcessing, Job
from trollflow2.plugins import (check_metadata, check_sunlight_coverage, check_valid_data_fraction, covers,
                                metadata_alias)
from trollflow2.schema import ProductListError
from trollflow2.tests.utils import make_product_list

FILTER_WORKERS = """
workers:
  - fun: !!python/name:trollflow2.plugins.create_scene
  - fun: !!python/name:trollflow2.plugins.metadata_alias
  - fun: !!python/name:trollflow2.plugins.load_composites
  - fun: !!python/name:trollflow2.plugins.check_metadata
  - fun: !!python/name:trollflow2.plugins.covers
  - fun: !!python/name:trollflow2.plugins.check_sunlight_coverage
  - fun: !!python/name:trollflow2.plugins.resample
  - fun: !!python/name:trollflow2.plugins.check_valid_data_fraction
  - fun: !!python/name:trollflow2.plugins.save_datasets
"""
NOW = dt.datetime.now(dt.timezone.utc)
MDA = {"platform_name": "NOAA-19", "sensor": "avhrr-3", "start_time": NOW - dt.timedelta(minutes=90),
       "end_time": NOW - dt.timedelta(minutes=80)}


def _job(text="", base=None, mda=None, **kwargs):
    if base is None:
        product_list = make_product_list(text, workers=FILTER_WORKERS)
    else:
        product_list = make_product_list(text, base=base, workers=FILTER_WORKERS)
    return Job(input_files=[], product_list=product_list, mda=dict(MDA if mda is None else mda), **kwargs)


def test_check_metadata_accepts():
    """Test that accepted metadata pass."""
    check_metadata(_job("check_metadata: {platform_name: [NOAA-19, NOAA-20], sensor: [avhrr-3]}\n"))


def test_check_metadata_rejects():
    """Test that other metadata stop the processing."""
    with pytest.raises(AbortProcessing, match="'platform_name' value 'NOAA-19' is not in"):
        check_metadata(_job("check_metadata: {platform_name: [NOAA-20]}\n"))


def test_check_metadata_list_values():
    """Test that all the items of list values need to be accepted."""
    job = _job("check_metadata: {sensor: [avhrr-3, mhs]}\n", mda={**MDA, "sensor": ["avhrr-3", "mhs"]})
    check_metadata(job)
    job.mda["sensor"] = ["avhrr-3", "amsu-a"]
    with pytest.raises(AbortProcessing):
        check_metadata(job)


def test_check_metadata_unknown_items(caplog):
    """Test that unknown metadata items are not checked."""
    check_metadata(_job("check_metadata: {orbit_number: [1, 2]}\n"))
    assert "Metadata item 'orbit_number' is not known" in caplog.text


@pytest.mark.parametrize(("minutes", "age", "aborts"), [
    (-60, 90, True), (-60, 30, False), (60, 30, True), (60, 90, False)])
@pytest.mark.parametrize("aware", [True, False])
def test_check_metadata_start_time(minutes, age, aborts, aware):
    """Test that a negative start time is the maximum age, and a positive the minimum age."""
    start_time = NOW - dt.timedelta(minutes=age)
    if not aware:
        start_time = start_time.replace(tzinfo=None)
    job = _job(f"check_metadata: {{start_time: {minutes}}}\n", mda={**MDA, "start_time": start_time})
    if aborts:
        with pytest.raises(AbortProcessing, match="older" if minutes < 0 else "newer"):
            check_metadata(job)
    else:
        check_metadata(job)


@pytest.mark.parametrize(("text", "expected"), [
    ("check_metadata: {start_time: 0}\n", "'check_metadata' in the root: 'start_time' must be a non-zero"),
    ("check_metadata: {platform_name: {a: b}}\n", "'check_metadata' in the root: the accepted values of"),
])
def test_check_metadata_is_validated(text, expected):
    """Test that the metadata checks are validated."""
    with pytest.raises(ProductListError, match=expected):
        _job(text)


def test_check_metadata_on_platform_name_has_to_be_after_loading():
    """Test that checking the platform name before it's known is refused."""
    workers = FILTER_WORKERS.replace("  - fun: !!python/name:trollflow2.plugins.check_metadata\n", "").replace(
        "  - fun: !!python/name:trollflow2.plugins.metadata_alias\n",
        "  - fun: !!python/name:trollflow2.plugins.check_metadata\n")
    with pytest.raises(ProductListError, match="worker check_metadata uses platform_name, so it has to be after"):
        make_product_list("check_metadata: {platform_name: [NOAA-19]}\n", workers=workers)
    make_product_list("check_metadata: {sensor: [avhrr-3]}\n", workers=workers)


def test_metadata_alias():
    """Test replacing metadata values with aliases."""
    job = _job("metadata_aliases: {platform_name: {NOAA-19: noaa19}, sensor: {avhrr-3: avhrr/3}}\n",
               mda={**MDA, "sensor": ["avhrr-3", "mhs"]})
    metadata_alias(job)
    assert job.mda["platform_name"] == "noaa19"
    assert job.mda["sensor"] == ["avhrr/3", "mhs"]


def test_metadata_alias_is_validated():
    """Test that the aliases are validated."""
    with pytest.raises(ProductListError, match="the aliases of 'platform_name' must be a mapping"):
        _job("metadata_aliases: {platform_name: noaa19}\n")


@pytest.mark.parametrize(("fraction", "aborts"), [(0.1, True), (0.5, False)])
def test_covers(fraction, aborts):
    """Test that the processing is stopped when the coverage is too low."""
    job = _job("min_coverage: 20\n")
    with mock.patch("trollsched.satpass.Pass") as pass_class:
        pass_class.return_value.area_coverage.return_value = fraction
        if aborts:
            with pytest.raises(AbortProcessing, match="Area coverage 10.00% is below the minimum 20.00%"):
                covers(job)
        else:
            covers(job)
    pass_class.assert_called_once_with("NOAA-19", MDA["start_time"], MDA["end_time"], instrument="avhrr-3")
    assert job.mda["area_coverage_percent"] == pytest.approx(fraction * 100)


def test_covers_in_satellite_projection():
    """Test that the coverage isn't checked in satellite projection."""
    job = _job("min_coverage: 20\n", base="""
area: null
output_dir: /data/out
fname_pattern: "{productname}.{format}"
products:
  overview: {}
""")
    with mock.patch("trollsched.satpass.Pass") as pass_class:
        covers(job)
    pass_class.assert_not_called()


def test_covers_has_to_be_after_loading():
    """Test that covers needs the platform name from the data."""
    with pytest.raises(ProductListError, match="worker covers has to be after load_composites"):
        make_product_list(workers="""
workers:
  - fun: !!python/name:trollflow2.plugins.create_scene
  - fun: !!python/name:trollflow2.plugins.covers
""")


SUNLIGHT_PRODUCTS = """
area: euron1
output_dir: /data/out
fname_pattern: "{productname}.{format}"
products:
  day: {sunlight_coverage: {min: 20}}
  day_in_pass: {sunlight_coverage: {min: 20, check_pass: true}}
  night: {sunlight_coverage: {max: 40}}
  anytime: {}
"""


def test_check_sunlight_coverage():
    """Test removing the products with too low or high sunlight coverage."""
    job = _job(base=SUNLIGHT_PRODUCTS)
    coverages = {False: 0.3, True: 0.1}
    with (mock.patch("trollflow2.plugins.filters.get_sunlight_coverage",
                     side_effect=lambda area_def, start_time, overpass: coverages[overpass is not None]) as get,
          mock.patch("trollflow2.plugins.filters._create_pass") as create_pass):
        check_sunlight_coverage(job)
    assert list(job.products) == ["day", "night", "anytime"]
    assert get.call_count == 2
    create_pass.assert_called_once_with(job.mda)
    assert get.call_args_list[0][0][0].area_id == "euron1"


def test_check_sunlight_coverage_in_satellite_projection(scene, area_def):
    """Test that the area of the data is used in satellite projection."""
    job = _job("sunlight_coverage: {max: 40}\n", base="""
area: null
output_dir: /data/out
fname_pattern: "{productname}.{format}"
products:
  chanel_5: {}
  missing: {}
""", scene=scene)
    with mock.patch("trollflow2.plugins.filters.get_sunlight_coverage", return_value=0.5) as get:
        check_sunlight_coverage(job)
    get.assert_called_once_with(area_def, MDA["start_time"], None)
    assert list(job.products) == ["missing"]


def test_get_sunlight_coverage():
    """Test computing the sunlight coverage."""
    from satpy.area import get_area_def

    from trollflow2.plugins.filters import get_sunlight_coverage
    area_def = get_area_def("euron1")
    assert get_sunlight_coverage(area_def, dt.datetime(2022, 6, 21, 12)) == 1.0
    assert get_sunlight_coverage(area_def, dt.datetime(2022, 12, 21, 0)) == 0.0
    assert 0 < get_sunlight_coverage(area_def, dt.datetime(2022, 3, 21, 6)) < 1


@pytest.mark.parametrize(("text", "expected"), [
    ("sunlight_coverage: {min: 10, mx: 20}\n", "unknown item 'mx'"),
    ("sunlight_coverage: {check_pass: true}\n", "give 'min' and/or 'max'"),
    ("sunlight_coverage: {min: '10'}\n", "'min' must be a number"),
])
def test_sunlight_coverage_is_validated(text, expected):
    """Test that the sunlight coverage settings are validated."""
    with pytest.raises(ProductListError, match=expected):
        _job(text)


def test_check_valid_data_fraction(scene):
    """Test removing the products with too little valid data, in satellite projection."""
    scene["chanel_5"].data[:15] = np.nan
    job = _job(base="""
area: null
output_dir: /data/out
fname_pattern: "{productname}.{format}"
products:
  chanel_5: {min_valid_data_fraction: 60}
  chanel_6: {min_valid_data_fraction: 60}
""", scene=scene, resampled_scene=scene)
    check_valid_data_fraction(job)
    assert list(job.products) == ["chanel_6"]


def test_check_valid_data_fraction_relative_to_the_coverage(scene):
    """Test that the valid data fraction is relative to the coverage of the area."""
    scene["chanel_5"].data[:15] = np.nan
    job = _job("min_valid_data_fraction: 60\n", base="""
area: euron1
output_dir: /data/out
fname_pattern: "{productname}.{format}"
products:
  chanel_5: {}
""", scene=scene, resampled_scene=scene)
    with mock.patch("trollflow2.plugins.filters.get_area_coverage", return_value=60):
        check_valid_data_fraction(job)
    assert list(job.products) == ["chanel_5"]
