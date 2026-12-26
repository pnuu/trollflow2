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
"""The schema of the product list, and its validation.

A product list has three levels of settings: the root, the products and the
formats of the products. Every setting is declared with its types and the
levels it is allowed at. The settings used by every chain are in
:data:`CORE_SETTINGS`; the settings of a worker are declared with the
:func:`worker` decorator, and are only allowed when the worker is in the
``workers`` of the product list.
"""

import difflib
import inspect
from dataclasses import dataclass
from typing import Callable

ROOT = "root"
PRODUCT = "product"
FORMAT = "format"
ALL_LEVELS = frozenset({ROOT, PRODUCT, FORMAT})
NUMBER = (int, float)
#: The top-level items that are not settings
SECTIONS = ("area", "products", "workers")
#: The schemes of remote output directories, uploaded from a local staging zone
REMOTE_SCHEMES = ("s3",)


class ProductListError(ValueError):
    """The product list is not valid."""

    def __init__(self, problems):
        """Create the error from a list of *problems*."""
        self.problems = list(problems)
        super().__init__("Invalid product list:\n" + "\n".join(f"  - {problem}" for problem in self.problems))


@dataclass(frozen=True)
class Setting:
    """A product list setting.

    Attributes:
        types: The allowed types of the value.
        levels: The levels the setting is allowed at.
        check: An optional function checking the value further, returning a
            list of problems.
    """

    types: tuple
    levels: frozenset = ALL_LEVELS
    check: Callable | None = None


def worker(settings=None, after=(), check=None):
    """Declare a function as a worker.

    Args:
        settings: The product list settings the worker uses, as a dictionary
            of :class:`Setting`.
        after: The names of the workers that have to be run before this one.
        check: An optional function ``check(config, worker_names)`` checking
            the product list further, returning a list of problems.
    """
    def _declare(fun):
        fun.settings = dict(settings or {})
        fun.after = tuple(after)
        fun.check_config = check
        return fun
    return _declare


def _check_formats(formats):
    problems = []
    for i, fmt in enumerate(formats):
        if not isinstance(fmt, dict):
            problems.append(f"format {i} is not a mapping")
        elif "format" not in fmt:
            problems.append(f"format {i} has no 'format'")
    if not formats:
        problems.append("there are no formats")
    return problems


CORE_SETTINGS = {
    "output_dir": Setting((str,)),
    "fname_pattern": Setting((str,)),
    "formats": Setting((list,), frozenset({ROOT, PRODUCT}), _check_formats),
    "format": Setting((str,), frozenset({FORMAT})),
    "writer": Setting((str,)),
    "writer_kwargs": Setting((dict,)),
    "productname": Setting((str,), frozenset({PRODUCT, FORMAT})),
    "areaname": Setting((str,), frozenset({ROOT})),
    "resolution": Setting(NUMBER, frozenset({ROOT, PRODUCT})),
    "staging_zone": Setting((str,)),
    "use_tmp_file": Setting((bool,)),
    "s3_kwargs": Setting((dict,), frozenset({ROOT})),
}

_RESAMPLER_OPTION = "Give the resampler options in 'resample_kwargs'."
_ONE_AREA = "A product list has a single 'area'; write a product list, and run a pytroll-runner, for each area."
_NOT_SUPPORTED = "It is not supported any more."
#: Settings of earlier versions, with what to do instead
REMOVED_SETTINGS = {
    "areas": _ONE_AREA,
    "priority": _ONE_AREA,
    "subscribe_topics": "Configure the topics in the 'subscriber_config' of pytroll-runner.",
    "publish_topic": "Configure the topic in the 'publisher_config' of pytroll-runner.",
    "extra_metadata": "Use 'static_metadata' in the 'publisher_config' of pytroll-runner.",
    "dispatch": _NOT_SUPPORTED + " Dispatch the files published by pytroll-runner, eg. with Trollmoves.",
    "coverage_by_collection_area": _NOT_SUPPORTED,
    "dask_distributed": _NOT_SUPPORTED,
    "crash_handlers": _NOT_SUPPORTED,
    "fsspec_cache": _NOT_SUPPORTED,
    "eager_writing": _NOT_SUPPORTED,
    "call_on_done": _NOT_SUPPORTED,
    "early_moving": _NOT_SUPPORTED,
    "decorate": _NOT_SUPPORTED,
    "overviews": _NOT_SUPPORTED,
    "use_extern_calib": _NOT_SUPPORTED,
    "ppp_config_dir": "Set the SATPY_CONFIG_PATH environment variable instead.",
    "use_min_area": "Use 'use_coarsest_area'.",
    "use_max_area": "Use 'use_finest_area'.",
    "min_sunlight_coverage": "Use 'sunlight_coverage' with 'min'.",
    "sunzen_check_lon": "The sza_check plugin was removed, use check_sunlight_coverage.",
    "sunzen_check_lat": "The sza_check plugin was removed, use check_sunlight_coverage.",
    "sunzen_minimum_angle": "The sza_check plugin was removed, use check_sunlight_coverage.",
    "sunzen_maximum_angle": "The sza_check plugin was removed, use check_sunlight_coverage.",
    **{option: _RESAMPLER_OPTION for option in (
        "radius_of_influence", "reduce_data", "cache_dir", "mask_area", "epsilon", "rows_per_scan", "persist",
        "chunks", "fill_value", "weight_count", "weight_min", "weight_distance_max", "weight_delta_max",
        "weight_sum_min", "maximum_weight_mode")},
}


def validate(config):
    """Validate the product list *config*, as read from the YAML file.

    Raises:
        ProductListError: listing all the problems found.
    """
    if not isinstance(config, dict):
        raise ProductListError(["the product list is not a mapping"])
    if "product_list" in config:
        raise ProductListError([
            "the product list is in the old format, with the areas under 'product_list'; see the documentation "
            "on migrating product lists"])
    problems = [f"'{section}' is missing" for section in SECTIONS if section not in config]
    if problems:
        raise ProductListError(problems)
    workers = _get_workers(config["workers"], problems)
    known = dict(CORE_SETTINGS)
    for fun in workers:
        known.update(getattr(fun, "settings", {}))
    if not (config["area"] is None or isinstance(config["area"], str)):
        problems.append(f"'area' must be the name of a single area, or null, got {config['area']!r}")
    for location, level, items in _iter_setting_levels(config, problems):
        for key, value in items.items():
            problems.extend(_check_setting(key, value, level, location, known))
    if problems:
        raise ProductListError(problems)
    # The checks of the workers can rely on the product list being otherwise valid
    worker_names = [fun.__name__ for fun in workers]
    for fun in workers:
        if getattr(fun, "check_config", None) is not None:
            problems.extend(fun.check_config(config, worker_names))
    if problems:
        raise ProductListError(problems)


def _get_workers(workers, problems):
    """Get the worker functions, checking the worker configurations."""
    if not isinstance(workers, list) or not workers:
        problems.append("'workers' must be a non-empty list")
        return []
    funs = []
    for i, wrk in enumerate(workers):
        if not isinstance(wrk, dict) or not callable(wrk.get("fun")):
            problems.append(f"worker {i} must be a mapping with a callable 'fun'")
            continue
        fun = wrk["fun"]
        kwargs = {key: val for key, val in wrk.items() if key != "fun"}
        try:
            inspect.signature(fun).bind(None, **kwargs)
        except TypeError as err:
            problems.append(f"worker {fun.__name__}: {err}")
        except ValueError:  # no signature available
            pass
        missing = [name for name in getattr(fun, "after", ()) if name not in [f.__name__ for f in funs]]
        if missing:
            problems.append(f"worker {fun.__name__} has to be after {', '.join(missing)}")
        funs.append(fun)
    return funs


def _iter_setting_levels(config, problems):
    """Iterate over the settings of every level, as (location, level, settings)."""
    yield "the root", ROOT, {key: val for key, val in config.items() if key not in SECTIONS}
    products = config["products"]
    if not isinstance(products, dict) or not products:
        problems.append("'products' must be a non-empty mapping")
        return
    for name, product in products.items():
        if not (isinstance(name, str) or (isinstance(name, tuple) and all(isinstance(n, str) for n in name))):
            problems.append(f"product name {name!r} must be a string or a tuple of strings")
        if product is None:
            continue
        if not isinstance(product, dict):
            problems.append(f"product {name!r} must be a mapping")
            continue
        yield f"product {name!r}", PRODUCT, product
        formats = product.get("formats", [])
        for i, fmt in enumerate(formats if isinstance(formats, list) else []):
            if isinstance(fmt, dict):
                yield f"format {i} of product {name!r}", FORMAT, fmt
    for i, fmt in enumerate(config.get("formats") if isinstance(config.get("formats"), list) else []):
        if isinstance(fmt, dict):
            yield f"root format {i}", FORMAT, fmt


def _check_setting(key, value, level, location, known):
    """Check a single setting, returning the problems."""
    if key not in known:
        return [_unknown_setting(key, location, known)]
    setting = known[key]
    if level not in setting.levels:
        return [f"'{key}' in {location} is only allowed in: {', '.join(sorted(setting.levels))}"]
    if not _is_of_type(value, setting.types):
        types = " or ".join(typ.__name__ for typ in setting.types)
        return [f"'{key}' in {location} must be {types}, got {value!r}"]
    if setting.check is not None:
        return [f"'{key}' in {location}: {problem}" for problem in setting.check(value)]
    return []


def _unknown_setting(key, location, known):
    if key in REMOVED_SETTINGS:
        return f"'{key}' in {location} is not a setting any more. {REMOVED_SETTINGS[key]}"
    for name, fun in _builtin_workers():
        if key in fun.settings:
            return f"'{key}' in {location} is a setting of the {name} worker, which is not in the workers"
    close = difflib.get_close_matches(str(key), [str(name) for name in known], n=1)
    hint = f" Did you mean '{close[0]}'?" if close else ""
    return f"unknown setting '{key}' in {location}.{hint}"


def _builtin_workers():
    from trollflow2 import plugins
    from trollflow2.plugins import s3
    for module in (plugins, s3):
        for name in module.__all__:
            fun = getattr(module, name)
            if hasattr(fun, "settings"):
                yield name, fun


def _is_of_type(value, types):
    if isinstance(value, bool) and bool not in types:
        return False
    return isinstance(value, types)


def get_setting_values(config, key):
    """Get the values of the setting *key* at all the levels of the product list *config*."""
    values = []
    for _location, _level, items in _iter_setting_levels(config, []):
        if key in items:
            values.append(items[key])
    return values
