Product list
------------

A product list configures the products of a single area: the area, the
products, the plugins (``workers``) to run, and the settings shared by the
products.  The area is given with ``area``, as defined in ``areas.yaml``, or
as ``null`` to save the data in satellite projection.  To produce images of
several areas, write a product list for each of them.

The top-level items other than ``area``, ``products``, ``workers``,
``dask_distributed`` and ``crash_handlers`` are settings shared by all the
products.  A setting can be overridden for a single product by giving it in
the product, and for a single format of a product by giving it in the
format.

 - ``resolution`` is available only at the root and product levels
 - ``productname``, ``areaname`` are the names to use for product and area
   in the filename. If not provided, they default to the actual product
   and area names.

Example
*******

.. code-block:: yaml

  area: baws
  areaname: baws
  output_dir: &output_dir
    "/data/{variant}/"
  # For S3 object storage
  # output_dir: &output_dir
  #   "s3://bucket/"
  use_extern_calib: false
  fname_pattern: &fname
    "{platform_name}_{start_time:%Y%m%d_%H%M}_{areaname}_{productname}.{format}"
  reader: avhrr_l1b_aapp
  mask_area: True
  delay_composites: True
  use_tmp_file: True
  # For temporary storage of files for certain writers and S3 storage
  # staging_zone: /path/to/local/directory/
  # `variant` is given to satpy_cli with `--mda variant=...`
  metadata_aliases:
    variant:
      EARS: regional
      DR: direct_readout
  check_metadata:
    platform_name:
    - NOAA-19
    - Metop-A
    - Metop-B
    - Metop-C
    sensor:
    - avhrr-3

  min_coverage: 25

  products:
    overview_sun:
      sunlight_coverage:
        min: 10
        check_pass: True
      productname: overview
      output_dir: "/data/some/other/place"
      formats:
        - format: png
          writer: simple_image
          fname_pattern: "{start_time:%Y%m%d_%H%M}_{platform_name:s}_{productname:s}_{variant:s}.{format}"
    ("1", "2"):  # This will load both channels one and two, but will keep them together when being saved to a single file.
      productname: visible_channels
      formats:
        - format: nc
          writer: cf
          fname_pattern: "{start_time:%Y%m%d_%H%M}_{platform_name:s}_{productname:s}_{variant:s}.{format}"
    green_snow:
      sunlight_coverage:
        min: 10
        check_pass: True
      productname: green_snow
      formats:
        - format: tif
          writer: geotiff
          fname_pattern: "{start_time:%Y%m%d_%H%M}_{platform_name:s}_{productname:s}_{variant:s}.{format}"
    natural_color_sun:
      sunlight_coverage:
        min: 10
        check_pass: True
      productname: natural_color
      formats:
        - format: tif
          writer: geotiff
          fname_pattern: "{start_time:%Y%m%d_%H%M}_{platform_name:s}_natural_{variant:s}.{format}"
    cloudtop:
      productname: cloudtop
      formats:
        - format: tif
          writer: geotiff
          fname_pattern: "{start_time:%Y%m%d_%H%M}_{platform_name:s}_{productname:s}_{variant:s}.{format}"

  workers:
    - fun: !!python/name:trollflow2.plugins.create_scene
    - fun: !!python/name:trollflow2.plugins.check_sunlight_coverage
    - fun: !!python/name:trollflow2.plugins.covers
    - fun: !!python/name:trollflow2.plugins.load_composites
    - fun: !!python/name:trollflow2.plugins.resample
    - fun: !!python/name:trollflow2.plugins.save_datasets
    - fun: !!python/name:trollflow2.plugins.add_overviews
    # - fun: !!python/name:trollflow2.plugins.s3.uploader

Migrating from multi-area product lists
***************************************

Earlier versions of Trollflow2 configured several areas in one product list,
under ``product_list``, and ran them as a daemon, ``satpy_launcher.py``,
that listened to and published Posttroll messages itself.  Such a product
list is migrated as follows:

1. Write a product list for every area under ``product_list: areas:``.
   Move the items under ``product_list`` to the top level, except
   ``areas``, ``subscribe_topics`` and ``publish_topic``.  Then move the
   items of the area to the top level too, overriding the shared settings,
   with the area name as ``area``.  The nameless area ``null:`` becomes
   ``area: null``.  ``workers``, ``dask_distributed`` and
   ``crash_handlers`` stay as they are.
2. Remove ``priority``.  Every area is processed in its own process, in
   parallel with the others, so there is nothing to prioritise.  An area
   with a high priority can be given more ``workers`` in its pytroll-runner
   configuration.
3. Remove the ``FilePublisher`` worker, and ``extra_metadata`` and
   ``dispatch`` from the formats.  Publishing is done by pytroll-runner,
   with ``static_metadata`` for the extra metadata.  For dispatching, use
   for example the dispatcher of
   `Trollmoves <https://github.com/pytroll/trollmoves/>`_, triggered by the
   published messages.
4. Write a pytroll-runner configuration for every product list, see
   :doc:`launcher` and ``examples/runner.yaml``.  The ``subscribe_topics``
   become the ``topics`` of ``subscriber_config``, and ``publish_topic``
   the ``topic`` of ``publisher_config``.  The publish topic can't depend
   on the product.  Give the message metadata used in the product list,
   such as in ``fname_pattern`` or by the ``check_metadata`` and
   ``metadata_alias`` plugins, with ``--mda KEY={key}`` in the command.
