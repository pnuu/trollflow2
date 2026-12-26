"""Fixtures for the tests."""

import datetime as dt

import numpy as np
import pytest
import xarray as xr

START_TIME = dt.datetime(2022, 2, 2, 11, 22)
END_TIME = dt.datetime(2022, 2, 2, 11, 23)
ATTRS = {"start_time": START_TIME, "end_time": END_TIME, "platform_name": "sat1", "sensor": "nose"}


@pytest.fixture
def area_def():
    """Create a small lon/lat area."""
    from pyresample import create_area_def
    return create_area_def("test_area", "EPSG:4326", area_extent=(0, 40, 30, 70), resolution=1)


@pytest.fixture
def scene(area_def):
    """Create a scene with two datasets on *area_def*."""
    from satpy import Scene
    scn = Scene()
    for i, name in enumerate(["chanel_5", "chanel_6"]):
        data = np.arange(area_def.size, dtype=np.float32).reshape(area_def.shape) + i
        scn[name] = xr.DataArray(data, dims=("y", "x"), attrs={**ATTRS, "name": name, "area": area_def})
    return scn


@pytest.fixture
def cf_file(scene, tmp_path):
    """Save the *scene* to a CF file, for the satpy_cf_nc reader."""
    filename = tmp_path / "input" / "sat1-nose-20220202112200-20220202112300.nc"
    filename.parent.mkdir()
    scene.save_datasets(filename=str(filename), writer="cf")
    return str(filename)
