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
"""The workers of Trollflow2.

A worker is a function ``fun(job, **kwargs)``, given in the ``workers`` of
the product list with its keyword arguments::

    workers:
      - fun: !!python/name:trollflow2.plugins.create_scene
      - fun: !!python/name:mypackage.my_worker
        some_argument: 42

The settings a worker reads from the product list are declared with
:func:`trollflow2.schema.worker`.
"""

from trollflow2.job import AbortProcessing
from trollflow2.plugins.core import aggregate, create_scene, load_composites, resample
from trollflow2.plugins.filters import (
                                        check_metadata,
                                        check_sunlight_coverage,
                                        check_valid_data_fraction,
                                        covers,
                                        metadata_alias,
)
from trollflow2.plugins.saving import save_datasets

__all__ = ["AbortProcessing", "aggregate", "check_metadata", "check_sunlight_coverage", "check_valid_data_fraction",
           "covers", "create_scene", "load_composites", "metadata_alias", "resample", "save_datasets"]
