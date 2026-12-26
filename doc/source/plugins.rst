Plugins
=======

The plugins, called workers in the product list, are run in the order of
the ``workers`` list, each with its keyword arguments::

  workers:
    - fun: !!python/name:trollflow2.plugins.create_scene
    - fun: !!python/name:trollflow2.plugins.load_composites
    - fun: !!python/name:trollflow2.plugins.resample
    - fun: !!python/name:trollflow2.plugins.save_datasets

A worker is a function ``fun(job, **kwargs)`` that reads and changes the
:class:`trollflow2.job.Job`.  A worker can stop the processing by raising
:class:`trollflow2.job.AbortProcessing`, and the processing stops when no
products are left.  The settings a worker reads from the product list are
declared with the :func:`trollflow2.schema.worker` decorator, so that they
are validated::

  from trollflow2.schema import NUMBER, Setting, worker

  @worker(settings={"my_threshold": Setting(NUMBER)}, after=("load_composites",))
  def my_filter(job, verbose=False):
      for name, product in list(job.products.items()):
          if job.product_list.get("my_threshold", product=product, default=0) > 10:
              job.remove_product(name, "threshold exceeded")

The settings of a worker are only allowed when the worker is in the
``workers``, and the workers in ``after`` have to be before it.

Main plugins
------------

create_scene
  Creates the Satpy scene of the files, with ``reader`` and
  ``reader_kwargs``.  ``start_time``, ``end_time`` and ``sensor`` of the
  scene are added to the metadata.  Stops the processing if the files can't
  be read.

load_composites
  Loads the products, at their ``resolution``.  The composites are
  generated after resampling, unless ``delay_composites`` is ``false``.
  ``scene_load_kwargs`` are passed to ``Scene.load``.  The
  ``platform_name`` of the loaded data is added to the metadata.

aggregate
  Aggregates the scene with the keyword arguments of ``Scene.aggregate``
  given in ``aggregate``, eg. ``aggregate: {x: 2, y: 2}``.

resample
  Resamples the scene to the area with ``resampler`` (default ``nearest``),
  with the keyword arguments in ``resample_kwargs``, eg.
  ``resample_kwargs: {radius_of_influence: 5000}``.  With ``area: null``,
  the data are resampled to the coarsest or the finest area of the scene
  with ``use_coarsest_area: true`` or ``use_finest_area: true``, resampled
  with ``resampler: native``, or saved as they are.

save_datasets
  Saves the products in all their formats, see :doc:`product_list` for the
  settings, and computes them together.  The products missing from the
  scene are skipped.  With ``staging_zone`` and ``use_tmp_file``, the files
  are written in the staging zone or with a temporary name, and moved to
  their final names when all of them are complete.  If saving fails, the
  incomplete files are removed.

Filters
-------

The filters needing ``platform_name`` have to be after ``load_composites``.

check_metadata
  Stops the processing unless the metadata are among the accepted values::

    check_metadata:
      platform_name: [NOAA-19, Metop-B]
      sensor: [avhrr-3]
      start_time: -60

  ``start_time`` is a number of minutes: a negative number is the maximum
  age of the data (``-60`` skips data older than an hour), and a positive
  number the minimum age (``60`` skips data newer than an hour).

metadata_alias
  Replaces metadata values with aliases::

    metadata_aliases:
      platform_name:
        noaa19: NOAA-19

covers
  Stops the processing if the data cover less than ``min_coverage`` percent
  of the area, computed from the orbit with pytroll-schedule.  The coverage
  is added to the metadata as ``area_coverage_percent``.  Not done in
  satellite projection.

check_sunlight_coverage
  Removes the products whose sunlit fraction of the area is outside the
  limits of ``sunlight_coverage``, given at the root or for a product::

    sunlight_coverage:
      min: 10          # percent
      max: 80          # percent
      check_pass: true # only consider the area within the swath

  For day products give only ``min``, and for night products only ``max``.
  In satellite projection, the area of the product's data is used.

check_valid_data_fraction
  Removes the products with less valid data than
  ``min_valid_data_fraction`` percent of what is expected from the coverage
  of the area.  Has to be after ``resample``, and computes the checked
  products.

S3
--

uploader
  Uploads the files of a remote ``output_dir``, like ``s3://bucket/path``,
  from the ``staging_zone`` they were written to, with the ``s3_kwargs``.
  The local files are deleted after the upload unless
  ``delete_after_upload`` is ``false``.  Needs s3fs::

    output_dir: s3://bucket/images
    staging_zone: /data/staging
    s3_kwargs:
      endpoint_url: https://object-store.example.com
    workers:
      ...
      - fun: !!python/name:trollflow2.plugins.save_datasets
      - fun: !!python/name:trollflow2.plugins.s3.uploader

API
---

.. automodule:: trollflow2.plugins.core
    :members:

.. automodule:: trollflow2.plugins.saving
    :members:

.. automodule:: trollflow2.plugins.filters
    :members:

.. automodule:: trollflow2.plugins.s3
    :members:
