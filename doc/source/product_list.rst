Product list
============

A product list configures the products of a single area: the ``area``,
the ``products``, the plugins to run (``workers``), and the settings of the
processing.  The area is given as defined in ``areas.yaml``, or as ``null``
to save the data in satellite projection.  To produce images of several
areas, write a product list for each of them.

.. literalinclude:: ../../examples/pl.yaml
   :language: yaml

Levels of settings
------------------

Every top-level item other than ``area``, ``products`` and ``workers`` is a
setting.  A setting at the root is used for all the products, and can be
overridden for a product by giving it in the product, and for a format of a
product by giving it in the format::

  output_dir: /data/out
  formats:
    - format: tif
  products:
    overview: {}             # /data/out, tif
    ir_108:
      output_dir: /data/ir   # /data/ir, tif and png
      formats:
        - format: tif
        - format: png
          output_dir: /data/png  # /data/png

The products without ``formats`` of their own are saved in the formats of
the root, or as GeoTIFF if there are none.  YAML anchors and aliases can be
used to share settings; every product gets copies of its own.

Products saved together
-----------------------

A product named with a tuple, like ``("1", "2")``, loads all the datasets
in it and saves them together in one file, for example as NetCDF.

Validation
----------

The product list is validated when it is read.  Unknown settings, settings
at a level they are not allowed at, values of a wrong type, settings of
workers that are not in the ``workers``, and workers in an impossible order
are all reported at once, and nothing is processed.  The settings of the
earlier versions of Trollflow2 are reported with what to use instead, see
:doc:`migration`.

The settings of a custom worker are declared with
:func:`trollflow2.schema.worker`, see :doc:`plugins`.

Settings
--------

The settings used by every product list:

============== ===================== ===================================================================
Setting        Levels                Description
============== ===================== ===================================================================
output_dir     root, product, format The directory of the files, composed like ``fname_pattern``.
                                     ``s3://`` directories need ``staging_zone`` and the ``uploader``.
fname_pattern  root, product, format The name of the files, as a trollsift pattern.
formats        root, product         The formats to save, a list of mappings with ``format``.
format         format                The format, used as the extension, eg. ``tif``.
writer         root, product, format The Satpy writer.  Defaults for ``tif`` (geotiff), ``nc`` (cf), and
                                     ``png`` and ``jpg`` (simple_image).
writer_kwargs  root, product, format Keyword arguments for the writer.
productname    product, format       The name of the product in the file names, defaults to the product.
areaname       root                  The name of the area in the file names, defaults to the area.
resolution     root, product         The resolution to load the products at.
staging_zone   root, product, format A directory to write the files to first, moving them to
                                     ``output_dir`` when they are complete.
use_tmp_file   root, product, format Write the files with a temporary name first, renaming them when
                                     they are complete.
s3_kwargs      root                  Keyword arguments for ``s3fs.S3FileSystem``, eg. ``endpoint_url``.
============== ===================== ===================================================================

The fields of ``output_dir`` and ``fname_pattern`` are the metadata of the
data (``start_time``, ``end_time``, ``sensor`` and ``platform_name``, and
``area_coverage_percent`` from ``covers``), and ``area``, ``areaname``,
``product``, ``productname`` and ``format``.  ``area`` is ``None`` in
satellite projection.

The settings of the workers are described in :doc:`plugins`.

API
---

.. automodule:: trollflow2.config
    :members:

.. automodule:: trollflow2.schema
    :members:
