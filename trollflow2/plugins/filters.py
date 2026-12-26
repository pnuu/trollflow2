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
"""The workers filtering the processing."""

import datetime as dt
import logging

import dask

from trollflow2.job import AbortProcessing
from trollflow2.plugins.core import create_data_query
from trollflow2.schema import NUMBER, PRODUCT, ROOT, Setting, worker

logger = logging.getLogger(__name__)
_ROOT_ONLY = frozenset({ROOT})
_ROOT_AND_PRODUCT = frozenset({ROOT, PRODUCT})
#: The metadata only known once the data are loaded
_LOADED_METADATA = ("platform_name",)


def _check_after_loading(worker_name, keys):
    """Create a check that *worker_name* is after load_composites if it uses the metadata *keys*."""
    def _check(config, worker_names):
        needed = [key for key in keys(config) if key in _LOADED_METADATA]
        if not needed or worker_name not in worker_names:
            return []
        if "load_composites" in worker_names[:worker_names.index(worker_name)]:
            return []
        return [f"worker {worker_name} uses {', '.join(needed)}, so it has to be after load_composites"]
    return _check


def _check_metadata_checks(checks):
    problems = []
    for key, val in checks.items():
        if key == "start_time":
            if isinstance(val, bool) or not isinstance(val, int) or val == 0:
                problems.append(f"'start_time' must be a non-zero number of minutes, got {val!r}")
        elif not isinstance(val, (list, str, int, float)):
            problems.append(f"the accepted values of {key!r} must be a list, got {val!r}")
    return problems


@worker(settings={"check_metadata": Setting((dict,), _ROOT_ONLY, _check_metadata_checks)},
        check=_check_after_loading("check_metadata", lambda config: config.get("check_metadata", {})))
def check_metadata(job):
    """Stop the processing unless the metadata are accepted by ``check_metadata``.

    For every item of ``check_metadata``, the metadata item of the same name
    has to be one of the listed values. ``start_time`` is a number of
    minutes instead: a negative number is the maximum age of the data, eg.
    ``-60`` skips data older than an hour, and a positive number the minimum
    age, eg. ``60`` skips data newer than an hour.
    """
    checks = job.product_list.get("check_metadata")
    if checks is None:
        return
    for key, val in checks.items():
        if key not in job.mda:
            logger.warning("Metadata item %r is not known, not checking it.", key)
            continue
        if key == "start_time":
            _check_age(job.mda[key], val)
        else:
            _check_values(key, job.mda[key], val)


def _check_age(start_time, minutes):
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=dt.timezone.utc)
    age = dt.datetime.now(dt.timezone.utc) - start_time
    limit = dt.timedelta(minutes=abs(minutes))
    if minutes < 0 and age > limit:
        raise AbortProcessing(f"The data are older than {limit}.")
    if minutes > 0 and age < limit:
        raise AbortProcessing(f"The data are newer than {limit}.")


def _check_values(key, value, accepted):
    accepted = accepted if isinstance(accepted, list) else [accepted]
    values = value if isinstance(value, (list, tuple, set)) else [value]
    rejected = [item for item in values if item not in accepted]
    if rejected:
        raise AbortProcessing(f"Metadata {key!r} value {value!r} is not in {accepted!r}.")


def _check_aliases(aliases):
    return [f"the aliases of {key!r} must be a mapping" for key, val in aliases.items() if not isinstance(val, dict)]


@worker(settings={"metadata_aliases": Setting((dict,), _ROOT_ONLY, _check_aliases)})
def metadata_alias(job):
    """Replace metadata values with the aliases given in ``metadata_aliases``.

    For example, ``metadata_aliases: {platform_name: {noaa19: NOAA-19}}``.
    The items of list values are replaced one by one.
    """
    aliases = job.product_list.get("metadata_aliases")
    if aliases is None:
        return
    for key, key_aliases in aliases.items():
        if key not in job.mda:
            continue
        value = job.mda[key]
        if isinstance(value, (list, tuple, set)):
            new_value = type(value)(key_aliases.get(item, item) for item in value)
        else:
            new_value = key_aliases.get(value, value)
        if new_value != value:
            logger.debug("Replacing metadata %r value %r with %r", key, value, new_value)
            job.mda[key] = new_value


def _get_sensor(mda):
    sensor = mda["sensor"]
    if isinstance(sensor, (list, tuple, set)):
        sensor = sorted(sensor)
        if len(sensor) > 1:
            logger.warning("Several sensors, using %s for the coverage.", sensor[0])
        sensor = sensor[0]
    return sensor


def _create_pass(mda):
    from trollsched.satpass import Pass
    return Pass(mda["platform_name"], mda["start_time"], mda["end_time"], instrument=_get_sensor(mda))


def _get_area_def(area):
    from satpy.area import get_area_def
    return get_area_def(area)


def get_area_coverage(mda, area):
    """Get the coverage of the pass described by the metadata *mda* over *area*, in percent."""
    overpass = _create_pass(mda)
    try:
        return 100 * overpass.area_coverage(_get_area_def(area))
    except AttributeError:
        return 100


@worker(settings={"min_coverage": Setting(NUMBER, _ROOT_ONLY)}, after=("load_composites",))
def covers(job):
    """Stop the processing if the data cover less than ``min_coverage`` percent of the area.

    The coverage is computed from the orbit of the satellite with
    pytroll-schedule, and added to the metadata as ``area_coverage_percent``.
    """
    min_coverage = job.product_list.get("min_coverage")
    if not min_coverage:
        return
    area = job.product_list.area
    if area is None:
        logger.info("No coverage check in satellite projection.")
        return
    coverage = get_area_coverage(job.mda, area)
    job.mda["area_coverage_percent"] = coverage
    if coverage < min_coverage:
        raise AbortProcessing(f"Area coverage {coverage:.2f}% is below the minimum {min_coverage:.2f}%.")
    logger.info("Area coverage %.2f%% is above the minimum %.2f%%.", coverage, min_coverage)


def _check_sunlight_coverage_config(config):
    problems = [f"unknown item {key!r}" for key in config if key not in ("min", "max", "check_pass")]
    for key in ("min", "max"):
        if key in config and (isinstance(config[key], bool) or not isinstance(config[key], NUMBER)):
            problems.append(f"{key!r} must be a number, got {config[key]!r}")
    if not isinstance(config.get("check_pass", False), bool):
        problems.append(f"'check_pass' must be a boolean, got {config['check_pass']!r}")
    if "min" not in config and "max" not in config:
        problems.append("give 'min' and/or 'max'")
    return problems


@worker(settings={"sunlight_coverage": Setting((dict,), _ROOT_AND_PRODUCT, _check_sunlight_coverage_config)},
        after=("load_composites",))
def check_sunlight_coverage(job):
    """Remove the products whose sunlit fraction of the area is outside the limits of ``sunlight_coverage``.

    ``sunlight_coverage`` has the limits ``min`` and/or ``max`` in percent,
    and ``check_pass: true`` to compute the sunlit fraction within the swath
    only. In satellite projection, the area of the product is used.
    """
    product_list = job.product_list
    coverages = {}
    for name, product in list(job.products.items()):
        config = product_list.get("sunlight_coverage", product)
        if config is None:
            continue
        area_def = _get_product_area_def(job, product)
        if area_def is None:
            continue
        check_pass = config.get("check_pass", False)
        key = (check_pass, id(area_def) if product_list.area is None else product_list.area)
        if key not in coverages:
            overpass = _create_pass(job.mda) if check_pass else None
            coverages[key] = 100 * get_sunlight_coverage(area_def, job.mda["start_time"], overpass)
        coverage = coverages[key]
        if "min" in config and coverage < config["min"]:
            job.remove_product(name, f"sunlight coverage {coverage:.1f}% is below {config['min']}%")
        elif "max" in config and coverage > config["max"]:
            job.remove_product(name, f"sunlight coverage {coverage:.1f}% is above {config['max']}%")


def _get_product_area_def(job, product):
    """Get the area definition of *product*: the area of the product list, or the area of the data."""
    if job.product_list.area is not None:
        return _get_area_def(job.product_list.area)
    scn = job.resampled_scene if job.resampled_scene is not None else job.scene
    for name in product.dataset_names:
        query = create_data_query(name, job.product_list.get("resolution", product))
        if query in scn:
            return scn[query].attrs["area"]
    logger.warning("No data for %s, not checking its sunlight coverage.", product.label)
    return None


def get_sunlight_coverage(area_def, start_time, overpass=None):
    """Get the sunlit fraction of *area_def* at *start_time*, within the *overpass* if given, between 0 and 1."""
    from pyorbital.astronomy import sun_zenith_angle
    from pyresample.boundary import Boundary
    from pyresample.geometry import get_geostationary_bounding_box
    from trollsched.spherical import get_twilight_poly

    if area_def.is_geostationary:
        area_poly = Boundary(*get_geostationary_bounding_box(area_def, nb_points=100)).contour_poly
    else:
        area_poly = area_def.boundary(vertices_per_side=100).contour_poly
    if overpass is not None:
        pass_poly = overpass.boundary.contour_poly
        cut_poly = area_poly.intersection(pass_poly)
        if cut_poly is None:
            if not area_poly._is_inside(pass_poly):
                return 0.0
            cut_poly = area_poly
    else:
        cut_poly = area_poly
    daylight = cut_poly.intersection(get_twilight_poly(start_time))
    if daylight is None:
        return 1.0 if sun_zenith_angle(start_time, *area_def.get_lonlat(0, 0)) < 90 else 0.0
    return daylight.area() / cut_poly.area()


@worker(settings={"min_valid_data_fraction": Setting(NUMBER, _ROOT_AND_PRODUCT)}, after=("resample",))
def check_valid_data_fraction(job):
    """Remove the products with less valid data than ``min_valid_data_fraction`` percent of the expected.

    The expected valid data is the coverage of the pass over the area, or
    all of the data in satellite projection. This computes the checked
    products, all together.
    """
    product_list = job.product_list
    scn = job.resampled_scene
    to_check = {}
    for name, product in job.products.items():
        min_fraction = product_list.get("min_valid_data_fraction", product)
        if min_fraction is None:
            continue
        query = create_data_query(product.dataset_names[0], product_list.get("resolution", product))
        if query in scn:
            to_check[name] = (query, min_fraction)
    if not to_check:
        return
    logger.info("Checking the valid data fraction of %d products.", len(to_check))
    persisted = dask.persist(*[scn[query] for query, _ in to_check.values()])
    for (query, _), data in zip(to_check.values(), persisted, strict=True):
        scn[query] = data
    expected = 1.0 if product_list.area is None else get_area_coverage(job.mda, product_list.area) / 100
    for name, (query, min_fraction) in to_check.items():
        valid = scn[query].notnull()
        actual = float(valid.sum() / valid.size)
        relative = actual / expected if expected else 0.0
        if not 0 <= relative < 1.05:
            logger.warning("Found %.1f%% valid data for %s, the expected coverage is likely wrong; keeping it.",
                           relative * 100, name)
        elif relative * 100 < min_fraction:
            job.remove_product(name, f"valid data fraction {relative:.1%} is below {min_fraction}%")


__all__ = ["check_metadata", "check_sunlight_coverage", "check_valid_data_fraction", "covers", "metadata_alias"]
