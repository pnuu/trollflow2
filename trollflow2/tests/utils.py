"""Utilities for the tests."""

import textwrap

from trollflow2.config import read_product_list

WORKERS = """
workers:
  - fun: !!python/name:trollflow2.plugins.create_scene
  - fun: !!python/name:trollflow2.plugins.load_composites
  - fun: !!python/name:trollflow2.plugins.resample
  - fun: !!python/name:trollflow2.plugins.save_datasets
"""

BASE = """
area: euron1
output_dir: /data/out
fname_pattern: "{productname}.{format}"
products:
  overview: {}
"""


def product_list_text(text="", workers=WORKERS, base=BASE):
    """Create the text of a product list, with *text* added to the *base* and the *workers*."""
    return textwrap.dedent(base) + textwrap.dedent(text) + textwrap.dedent(workers)


def make_product_list(text="", workers=WORKERS, base=BASE):
    """Read a product list with *text* added to the *base* and the *workers*."""
    return read_product_list(product_list_text(text, workers, base))
