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
"""Reading the product list.

A product list configures the products of a single area::

    area: euron1
    reader: avhrr_l1b_aapp
    output_dir: /data/out
    fname_pattern: "{start_time:%Y%m%d_%H%M}_{platform_name}_{area}_{productname}.{format}"
    formats:
      - format: tif
    products:
      overview: {}
      ("1", "2"):
        productname: visible
        formats:
          - format: nc
            writer: cf
    workers:
      - fun: !!python/name:trollflow2.plugins.create_scene
      ...

The settings are given at the root, and can be overridden for a product and
for a format of a product. See :mod:`trollflow2.schema` for the settings.
"""

import ast
import logging
import re
from dataclasses import dataclass, field

import yaml

from trollflow2.schema import ProductListError, validate

logger = logging.getLogger(__name__)
#: The formats of a product that has no formats configured
DEFAULT_FORMATS = ({"format": "tif"},)
#: The writers of the formats that have no writer configured
DEFAULT_WRITERS = {"tif": "geotiff", "nc": "cf", "png": "simple_image", "jpg": "simple_image"}

__all__ = ["DEFAULT_FORMATS", "DEFAULT_WRITERS", "Format", "Product", "ProductList", "ProductListError",
           "load_product_list", "read_product_list"]


class ProductListLoader(yaml.UnsafeLoader):
    """The YAML loader for product lists.

    Python objects can be constructed, for the workers, and scalars like
    ``("1", "2")`` are read as tuples, for products saved together. The
    tuple resolver is registered on this loader only, so that loading YAML
    elsewhere isn't affected.
    """


_TUPLE_ELEMENT = r' *([\w.-]+|"[\w\s.-]*"|\'[\w\s.-]*\') *'
_TUPLE_REGEX = re.compile(rf"^\({_TUPLE_ELEMENT}(,{_TUPLE_ELEMENT})*,? *\)$")


def _tuple_constructor(loader, node):
    """Construct a tuple of the elements of a ``(a, b)`` scalar."""
    value = loader.construct_scalar(node)
    elements = [element.strip() for element in value.strip()[1:-1].split(",")]
    return tuple(_parse_tuple_element(element) for element in elements if element)


def _parse_tuple_element(element):
    try:
        return str(ast.literal_eval(element))
    except (ValueError, SyntaxError):
        return element


ProductListLoader.add_constructor("!tuple", _tuple_constructor)
ProductListLoader.add_implicit_resolver("!tuple", _TUPLE_REGEX, ["("])


@dataclass
class Format:
    """A format a product is saved in.

    Attributes:
        settings: The settings of the format.
        filename: The name of the file the product was saved to, once saved.
        staged_filename: The local file the product was written to, when it
            still has to be uploaded to `filename`.
    """

    settings: dict
    filename: str | None = None
    staged_filename: str | None = None

    @property
    def name(self):
        """Get the name of the format."""
        return self.settings["format"]


@dataclass
class Product:
    """A product to produce.

    Attributes:
        name: The name of the product, or a tuple of names for products saved together.
        settings: The settings of the product.
        formats: The formats the product is saved in.
    """

    name: str | tuple
    settings: dict
    formats: list = field(default_factory=list)

    @property
    def dataset_names(self):
        """Get the names of the datasets of the product."""
        return self.name if isinstance(self.name, tuple) else (self.name,)

    @property
    def label(self):
        """Get a name of the product usable in file names."""
        return "_".join(self.dataset_names)


@dataclass
class ProductList:
    """A product list.

    Attributes:
        area: The name of the area, or None for satellite projection.
        settings: The settings at the root of the product list.
        products: The products, by name.
        workers: The workers, as dictionaries with the function ``fun`` and its keyword arguments.
    """

    area: str | None
    settings: dict
    products: dict
    workers: list

    @property
    def area_name(self):
        """Get the name of the area, ``"None"`` for satellite projection."""
        return str(self.area)

    def get(self, key, product=None, fmt=None, default=None):
        """Get the setting *key*, from the most specific level it is given at.

        The setting is looked up from the format *fmt*, then from the product
        *product*, and finally from the root of the product list.
        """
        if not isinstance(product, (Product, type(None))) or not isinstance(fmt, (Format, type(None))):
            raise TypeError("give the default of a setting with `default=`")
        for level in (fmt, product):
            if level is not None and key in level.settings:
                return level.settings[key]
        return self.settings.get(key, default)

    def get_writer(self, product, fmt):
        """Get the writer for the format *fmt* of *product*: the configured one, or the default for the format."""
        return self.get("writer", product, fmt, DEFAULT_WRITERS.get(fmt.name))


def load_product_list(filename):
    """Load and validate the product list in *filename*."""
    logger.debug("Reading product list %s", filename)
    with open(filename) as fid:
        return read_product_list(fid.read())


def read_product_list(text):
    """Read and validate the product list in the YAML *text*."""
    try:
        config = yaml.load(text, Loader=ProductListLoader)  # noqa: S506 -- the workers are Python objects
    except yaml.YAMLError as err:
        raise ProductListError([f"the product list is not valid YAML: {err}"]) from err
    config = _copy_tree(config)
    validate(config)
    return _create_product_list(config)


def _copy_tree(obj):
    """Copy the mappings and lists in *obj*, so that every node is a separate object.

    YAML aliases refer to the same objects as their anchors. `copy.deepcopy`
    would keep them shared, as it copies every object only once.
    """
    if isinstance(obj, dict):
        return {key: _copy_tree(val) for key, val in obj.items()}
    if isinstance(obj, list):
        return [_copy_tree(val) for val in obj]
    return obj


def _create_product_list(config):
    settings = {key: val for key, val in config.items() if key not in ("area", "products", "workers")}
    root_formats = settings.pop("formats", DEFAULT_FORMATS)
    products = {}
    for name, product_config in config["products"].items():
        product_settings = dict(product_config or {})
        formats = product_settings.pop("formats", root_formats)
        products[name] = Product(name, product_settings, [_create_format(fmt) for fmt in formats])
    return ProductList(config["area"], settings, products, config["workers"])


def _create_format(fmt):
    """Create a format of a product, with a copy of the settings, so every product has formats of its own."""
    return Format(_copy_tree(fmt))
