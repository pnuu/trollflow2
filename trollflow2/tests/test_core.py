"""Tests for the scene workers."""

from unittest import mock

import pytest

from trollflow2.job import AbortProcessing, Job
from trollflow2.plugins import aggregate, create_scene, load_composites, resample
from trollflow2.tests.conftest import END_TIME, START_TIME
from trollflow2.tests.utils import make_product_list


def _job(text="", base=None, **kwargs):
    product_list = make_product_list(text) if base is None else make_product_list(text, base=base)
    return Job(input_files=kwargs.pop("input_files", ["file1"]), product_list=product_list, **kwargs)


def test_create_scene_adds_the_scene_metadata(cf_file):
    """Test creating the scene, and that the times and the sensor are added to the metadata."""
    job = _job("reader: satpy_cf_nc\n", input_files=[cf_file])
    create_scene(job)
    assert job.scene.start_time == START_TIME
    assert job.mda == {"start_time": START_TIME, "end_time": END_TIME, "sensor": "nose"}


def test_create_scene_with_reader_kwargs():
    """Test that the reader kwargs are passed on."""
    job = _job("reader: avhrr_l1b_aapp\nreader_kwargs: {calibration_beta: 1}\n")
    with mock.patch("trollflow2.plugins.core.Scene") as scene:
        scene.return_value.sensor_names = {"avhrr-3", "mhs"}
        create_scene(job)
    scene.assert_called_once_with(filenames=["file1"], reader="avhrr_l1b_aapp",
                                  reader_kwargs={"calibration_beta": 1})
    assert job.mda["sensor"] == ["avhrr-3", "mhs"]


def test_create_scene_aborts_on_unreadable_files(tmp_path):
    """Test that the processing is stopped when the files can't be read."""
    job = _job("reader: satpy_cf_nc\n", input_files=[str(tmp_path / "missing.nc")])
    with pytest.raises(AbortProcessing, match="Failed creating scene"):
        create_scene(job)


def test_load_composites(cf_file):
    """Test loading the products, and that the platform name is added to the metadata."""
    job = _job("reader: satpy_cf_nc\n", base="""
    area: euron1
    output_dir: /data/out
    fname_pattern: "{productname}.{format}"
    products:
      chanel_5: {}
      chanel_6: {}
    """, input_files=[cf_file])
    create_scene(job)
    load_composites(job)
    assert sorted(job.scene.keys(), key=str)[0]["name"] == "chanel_5"
    assert {key["name"] for key in job.scene.keys()} == {"chanel_5", "chanel_6"}
    assert job.mda["platform_name"] == "sat1"


def test_load_composites_by_resolution():
    """Test that the products are loaded at their resolutions, with the configured options."""
    job = _job("delay_composites: false\nscene_load_kwargs: {upper_right_corner: NE}\n", base="""
    area: euron1
    output_dir: /data/out
    fname_pattern: "{productname}.{format}"
    products:
      overview: {}
      ("1", "2"): {}
      ir_108: {resolution: 3000}
      natural_color: {resolution: 3000}
    """, scene=mock.MagicMock(), mda={"platform_name": "given"})
    job.scene.values.return_value = []
    load_composites(job)
    assert job.scene.load.call_args_list == [
        mock.call(["1", "2", "overview"], generate=True, upper_right_corner="NE"),
        mock.call(["ir_108", "natural_color"], generate=True, upper_right_corner="NE", resolution=3000)]
    assert job.mda["platform_name"] == "given"


def test_load_composites_only_the_remaining_products():
    """Test that removed products are not loaded."""
    job = _job(scene=mock.MagicMock())
    job.scene.values.return_value = []
    job.products = {}
    load_composites(job)
    job.scene.load.assert_not_called()


def test_aggregate():
    """Test aggregating the scene."""
    job = Job(input_files=[], product_list=make_product_list("aggregate: {x: 2, y: 2}\n", workers="""
    workers:
      - fun: !!python/name:trollflow2.plugins.create_scene
      - fun: !!python/name:trollflow2.plugins.load_composites
      - fun: !!python/name:trollflow2.plugins.aggregate
    """), scene=mock.MagicMock())
    scn = job.scene
    aggregate(job)
    scn.aggregate.assert_called_once_with(x=2, y=2)
    assert job.scene is scn.aggregate.return_value


def test_aggregate_not_configured():
    """Test that nothing is done when aggregation isn't configured."""
    job = _job(scene=mock.MagicMock())
    scn = job.scene
    aggregate(job)
    scn.aggregate.assert_not_called()
    assert job.scene is scn


def test_resample_to_the_area():
    """Test resampling to the area of the product list, with the configured resampler and options."""
    job = _job("resampler: ewa\nresample_kwargs: {weight_count: 100}\n", scene=mock.MagicMock())
    resample(job)
    job.scene.resample.assert_called_once_with("euron1", resampler="ewa", weight_count=100)
    assert job.resampled_scene is job.scene.resample.return_value


def test_resample_default_resampler():
    """Test that the default resampler is nearest."""
    job = _job(scene=mock.MagicMock())
    resample(job)
    job.scene.resample.assert_called_once_with("euron1", resampler="nearest")


SATPROJ = """
area: null
output_dir: /data/out
fname_pattern: "{productname}.{format}"
products:
  overview: {}
"""


@pytest.mark.parametrize(("text", "area"), [("use_coarsest_area: true\n", "coarsest_area"),
                                            ("use_finest_area: true\n", "finest_area")])
def test_resample_satellite_projection_to_the_coarsest_or_finest_area(text, area):
    """Test resampling to the coarsest or the finest area of the scene."""
    job = _job(text + "resample_kwargs: {reduce_data: false}\n", base=SATPROJ, scene=mock.MagicMock())
    resample(job)
    target = getattr(job.scene, area).return_value
    job.scene.resample.assert_called_once_with(target, resampler="nearest", reduce_data=False)


def test_resample_satellite_projection_native():
    """Test resampling with the native resampler, with the resampler options."""
    job = _job("resampler: native\nresample_kwargs: {reduce_data: false}\n", base=SATPROJ, scene=mock.MagicMock())
    resample(job)
    job.scene.resample.assert_called_once_with(resampler="native", reduce_data=False)


def test_resample_satellite_projection_as_is():
    """Test that the composites are generated when the data are saved as they are."""
    job = _job(base=SATPROJ, scene=mock.MagicMock())
    job.scene.keys.return_value = ["a"]
    job.scene.wishlist = {"a", "b"}
    resample(job)
    job.scene.resample.assert_not_called()
    job.scene.load.assert_called_once_with({"a", "b"}, generate=True)
    assert job.resampled_scene is job.scene
