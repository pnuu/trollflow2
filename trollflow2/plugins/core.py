# Copyright (c) 2019-2026 Pytroll developers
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
"""The workers creating, loading and resampling the scene."""

import logging

from satpy import Scene
from satpy.dataset import DataQuery

from trollflow2.job import AbortProcessing
from trollflow2.schema import ROOT, Setting, worker

logger = logging.getLogger(__name__)
_ROOT_ONLY = frozenset({ROOT})


@worker(settings={"reader": Setting((str,), _ROOT_ONLY),
                  "reader_kwargs": Setting((dict,), _ROOT_ONLY)})
def create_scene(job):
    """Create the scene from the input files.

    The ``start_time``, ``end_time`` and ``sensor`` of the scene are added to
    the metadata of the job.
    """
    product_list = job.product_list
    logger.info("Creating scene")
    try:
        job.scene = Scene(filenames=job.input_files, reader=product_list.get("reader"),
                          reader_kwargs=product_list.get("reader_kwargs"))
    except ValueError as err:
        raise AbortProcessing(f"Failed creating scene: {err}") from err
    job.mda.setdefault("start_time", job.scene.start_time)
    job.mda.setdefault("end_time", job.scene.end_time)
    sensors = sorted(job.scene.sensor_names)
    job.mda.setdefault("sensor", sensors[0] if len(sensors) == 1 else sensors)


@worker(settings={"delay_composites": Setting((bool,), _ROOT_ONLY),
                  "scene_load_kwargs": Setting((dict,), _ROOT_ONLY)},
        after=("create_scene",))
def load_composites(job):
    """Load the products into the scene.

    The products are loaded at their configured ``resolution``. The
    composites are generated after the resampling, unless
    ``delay_composites`` is false. The ``platform_name`` of the loaded data
    is added to the metadata of the job.
    """
    product_list = job.product_list
    names_by_resolution = {}
    for product in job.products.values():
        resolution = product_list.get("resolution", product)
        names_by_resolution.setdefault(resolution, set()).update(product.dataset_names)
    generate = not product_list.get("delay_composites", default=True)
    load_kwargs = product_list.get("scene_load_kwargs", default={})
    for resolution, names in names_by_resolution.items():
        logger.info("Loading %s at resolution %s", ", ".join(sorted(names)), resolution or "any")
        kwargs = dict(load_kwargs) if resolution is None else {**load_kwargs, "resolution": resolution}
        job.scene.load(sorted(names), generate=generate, **kwargs)
    for dataset in job.scene.values():
        if "platform_name" in dataset.attrs:
            job.mda.setdefault("platform_name", dataset.attrs["platform_name"])
            break


@worker(settings={"aggregate": Setting((dict,), _ROOT_ONLY)}, after=("load_composites",))
def aggregate(job):
    """Aggregate the scene to a lower resolution, with the ``aggregate`` keyword arguments of `Scene.aggregate`."""
    kwargs = job.product_list.get("aggregate")
    if kwargs is None:
        return
    logger.info("Aggregating the scene.")
    job.scene = job.scene.aggregate(**kwargs)


def _check_resample_config(config, worker_names):
    problems = []
    for option in ("use_coarsest_area", "use_finest_area"):
        if config.get(option) and config["area"] is not None:
            problems.append(f"'{option}' can only be used with 'area: null'")
    if config.get("use_coarsest_area") and config.get("use_finest_area"):
        problems.append("only one of 'use_coarsest_area' and 'use_finest_area' can be used")
    return problems


@worker(settings={"resampler": Setting((str,), _ROOT_ONLY),
                  "resample_kwargs": Setting((dict,), _ROOT_ONLY),
                  "use_coarsest_area": Setting((bool,), _ROOT_ONLY),
                  "use_finest_area": Setting((bool,), _ROOT_ONLY)},
        after=("load_composites",), check=_check_resample_config)
def resample(job):
    """Resample the scene to the area of the product list.

    The ``resampler`` (default ``nearest``) is given the ``resample_kwargs``.
    With ``area: null``, the data are saved in satellite projection:
    resampled to the coarsest or the finest area of the scene with
    ``use_coarsest_area`` or ``use_finest_area``, resampled with the
    ``native`` resampler, or saved as they are.
    """
    product_list = job.product_list
    scn = job.scene
    resampler = product_list.get("resampler", default="nearest")
    kwargs = {"resampler": resampler, **product_list.get("resample_kwargs", default={})}
    if product_list.area is not None:
        logger.info("Resampling to %s with %s", product_list.area, resampler)
        job.resampled_scene = scn.resample(product_list.area, **kwargs)
    elif product_list.get("use_coarsest_area"):
        logger.info("Resampling to the coarsest area with %s", resampler)
        job.resampled_scene = scn.resample(scn.coarsest_area(), **kwargs)
    elif product_list.get("use_finest_area"):
        logger.info("Resampling to the finest area with %s", resampler)
        job.resampled_scene = scn.resample(scn.finest_area(), **kwargs)
    elif resampler == "native":
        logger.info("Resampling with the native resampler")
        job.resampled_scene = scn.resample(**kwargs)
    else:
        if not set(scn.keys()).issuperset(scn.wishlist):
            logger.debug("Generating the composites in satellite projection.")
            scn.load(scn.wishlist, generate=True)
        job.resampled_scene = scn


def create_data_query(name, resolution=None):
    """Create the query for the dataset *name*, with any modifiers."""
    return DataQuery(name=name, resolution=resolution or "*", modifiers="*")


__all__ = ["aggregate", "create_scene", "load_composites", "resample"]
