"""Tests for saving the products."""

import os
from unittest import mock

import pytest

from trollflow2.job import Job
from trollflow2.plugins import save_datasets
from trollflow2.tests.conftest import ATTRS
from trollflow2.tests.utils import WORKERS, make_product_list

UPLOAD_WORKERS = WORKERS + "  - fun: !!python/name:trollflow2.plugins.s3.uploader\n"


def _job(scene, tmp_path, text="", products="  chanel_5: {}\n", workers=WORKERS):
    base = f"""
area: euron1
output_dir: {tmp_path}/out/{{platform_name}}
fname_pattern: "{{start_time:%Y%m%d_%H%M}}_{{area}}_{{productname}}.{{format}}"
products:
{products}"""
    product_list = make_product_list(text, base=base, workers=workers)
    mda = {key: ATTRS[key] for key in ("start_time", "platform_name")}
    return Job(input_files=[], product_list=product_list, mda=mda, scene=scene, resampled_scene=scene)


def test_save_datasets(scene, tmp_path):
    """Test saving the products, recording the produced files."""
    job = _job(scene, tmp_path, products="""
  chanel_5:
    productname: ch5
    formats: [{format: tif}, {format: nc, writer: cf, productname: ch5_cf}]
  ("chanel_5", "chanel_6"): {formats: [{format: nc}]}
  chanel_6: {}
""")
    save_datasets(job)
    out = tmp_path / "out" / "sat1"
    expected = [str(out / name) for name in ("20220202_1122_euron1_ch5.tif", "20220202_1122_euron1_ch5_cf.nc",
                                             "20220202_1122_euron1_chanel_5_chanel_6.nc",
                                             "20220202_1122_euron1_chanel_6.tif")]
    assert job.produced_files == expected
    assert all(os.path.getsize(filename) > 0 for filename in expected)
    filenames = [fmt.filename for product in job.product_list.products.values() for fmt in product.formats]
    assert filenames == expected


def test_save_datasets_skips_missing_products(scene, tmp_path, caplog):
    """Test that products missing from the scene, even partly, are not saved."""
    job = _job(scene, tmp_path, products="""
  chanel_5: {}
  missing: {}
  ("chanel_5", "missing"): {}
""")
    save_datasets(job)
    assert [os.path.basename(filename) for filename in job.produced_files] == ["20220202_1122_euron1_chanel_5.tif"]
    assert "Not saving missing, missing from the scene: missing" in caplog.text
    assert "Not saving chanel_5_missing, missing from the scene: missing" in caplog.text


def test_save_datasets_only_the_remaining_products(scene, tmp_path):
    """Test that removed products are not saved."""
    job = _job(scene, tmp_path, products="  chanel_5: {}\n  chanel_6: {}\n")
    job.remove_product("chanel_5", "testing")
    save_datasets(job)
    assert [os.path.basename(filename) for filename in job.produced_files] == ["20220202_1122_euron1_chanel_6.tif"]


def test_save_datasets_with_writer_kwargs(tmp_path):
    """Test that the writer and its options are given to Satpy, and nothing else."""
    scene = mock.MagicMock()
    scene.__contains__.return_value = True
    job = _job(scene, tmp_path, "writer_kwargs: {fill_value: 0}\nuse_tmp_file: false\n", products="""
  chanel_5:
    formats:
      - format: tif
        writer: ninjogeotiff
        writer_kwargs: {fill_value: 255, ChannelID: 1}
""")
    with mock.patch("trollflow2.plugins.saving.compute_writer_results") as compute:
        save_datasets(job)
    filename = str(tmp_path / "out" / "sat1" / "20220202_1122_euron1_chanel_5.tif")
    scene.save_dataset.assert_called_once_with(mock.ANY, filename=filename, writer="ninjogeotiff", compute=False,
                                               fill_value=255, ChannelID=1)
    compute.assert_called_once_with([scene.save_dataset.return_value])


def test_save_datasets_through_the_staging_zone(scene, tmp_path):
    """Test that the files are written to the staging zone first, and moved when done."""
    staging = tmp_path / "staging"
    job = _job(scene, tmp_path, f"staging_zone: {staging}\n")
    save_datasets(job)
    assert os.path.getsize(job.produced_files[0]) > 0
    assert os.listdir(staging) == []


def test_save_datasets_with_temporary_files(scene, tmp_path):
    """Test that the files are written with temporary names first, and renamed when done."""
    job = _job(scene, tmp_path, "use_tmp_file: true\n", products="  chanel_5: {}\n  chanel_6: {}\n")
    with mock.patch("trollflow2.plugins.saving.compute_writer_results") as compute:
        def _check_temporary_files(results):
            names = os.listdir(tmp_path / "out" / "sat1")
            assert len(names) == 2
            assert all(name.startswith(f"tmp{os.getpid()}_") and name.endswith(".tif") for name in names)
            from satpy.writers.core.compute import compute_writer_results
            compute_writer_results(results)
        compute.side_effect = _check_temporary_files
        save_datasets(job)
    assert sorted(os.listdir(tmp_path / "out" / "sat1")) == ["20220202_1122_euron1_chanel_5.tif",
                                                            "20220202_1122_euron1_chanel_6.tif"]


def test_failed_saving_removes_the_staged_files(scene, tmp_path):
    """Test that the staged and temporary files are removed when saving fails."""
    staging = tmp_path / "staging"
    job = _job(scene, tmp_path, f"staging_zone: {staging}\nuse_tmp_file: true\n")
    with mock.patch("trollflow2.plugins.saving.compute_writer_results", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            save_datasets(job)
    assert os.listdir(staging) == []
    assert job.produced_files == []


def test_save_datasets_for_remote_output_dir(scene, tmp_path):
    """Test that files for a remote output directory are left in the staging zone for the uploader."""
    staging = tmp_path / "staging"
    job = _job(scene, tmp_path, f"output_dir: s3://bucket/{{platform_name}}\nstaging_zone: {staging}\n",
               workers=UPLOAD_WORKERS)
    save_datasets(job)
    assert job.produced_files == ["s3://bucket/sat1/20220202_1122_euron1_chanel_5.tif"]
    fmt = job.product_list.products["chanel_5"].formats[0]
    assert fmt.filename == "s3://bucket/sat1/20220202_1122_euron1_chanel_5.tif"
    assert fmt.staged_filename == str(staging / "20220202_1122_euron1_chanel_5.tif")
    assert os.path.getsize(fmt.staged_filename) > 0
