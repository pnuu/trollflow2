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
"""The job the workers are run on."""

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


class AbortProcessing(Exception):
    """Raised by a worker to skip the remaining workers."""


@dataclass
class Job:
    """The state of the processing, passed to every worker in turn.

    Attributes:
        input_files: The files to process.
        product_list: The product list, as a :class:`trollflow2.config.ProductList`.
        products: The products still to be produced, by name. Filters remove
            products from here, never from the product list.
        mda: The metadata of the data, used for example in the file names.
        scene: The scene created from the input files.
        resampled_scene: The scene resampled to the area of the product list.
        produced_files: The files written so far.
    """

    input_files: list
    product_list: object
    products: dict = field(default=None)
    mda: dict = field(default_factory=dict)
    scene: object = None
    resampled_scene: object = None
    produced_files: list = field(default_factory=list)

    def __post_init__(self):
        """Start with all the products of the product list."""
        if self.products is None:
            self.products = dict(self.product_list.products)

    def remove_product(self, name, reason):
        """Remove the product *name* from the products to produce, logging the *reason*."""
        if self.products.pop(name, None) is not None:
            logger.info("Removed product %s: %s", _product_label(name), reason)


def _product_label(name):
    return "/".join(name) if isinstance(name, tuple) else str(name)


def run_workers(job):
    """Run the workers of the product list on *job*, in order.

    Processing stops when a worker raises :class:`AbortProcessing`, or when
    no products are left.

    Returns:
        True if all the workers were run, False if the processing stopped early.
    """
    for wrk in job.product_list.workers:
        kwargs = {key: val for key, val in wrk.items() if key != "fun"}
        try:
            wrk["fun"](job, **kwargs)
        except AbortProcessing as err:
            logger.warning("Processing stopped: %s", err)
            return False
        if not job.products:
            logger.warning("No products left, skipping the remaining workers.")
            return False
    return True
