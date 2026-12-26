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
"""Trollflow2: run a Satpy product generation chain configured with a product list."""

from trollflow2.job import AbortProcessing, Job, run_workers

try:
    from trollflow2._version import version as __version__
except ImportError:  # not built, eg. a plain source checkout
    from importlib.metadata import PackageNotFoundError, version
    try:
        __version__ = version(__name__)
    except PackageNotFoundError:
        __version__ = "unknown"

__all__ = ["AbortProcessing", "Job", "__version__", "run_workers"]
