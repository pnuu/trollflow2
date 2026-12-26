Migrating from Trollflow2 0.19
==============================

Trollflow2 0.19 and earlier ran as a daemon, ``satpy_launcher.py``, that
listened to and published Posttroll messages itself, and configured several
areas in one product list.  Now ``satpy_cli`` processes a set of files once,
for a single area, and pytroll-runner does the messaging, see
:doc:`running`.

Product lists in the old format are refused.  Migrate them as follows:

1. Write a product list for every area under ``product_list: areas:``.
   Move the items under ``product_list`` to the top level, except ``areas``,
   ``subscribe_topics`` and ``publish_topic``.  Then move the items of the
   area to the top level too, with the area name as ``area``.  The nameless
   area ``null:`` becomes ``area: null``.
2. Write a pytroll-runner configuration for every product list, see
   ``examples/runner.yaml``.  The ``subscribe_topics`` become the
   ``topics`` of ``subscriber_config``, and ``publish_topic`` the ``topic``
   of ``publisher_config``; the topic can't depend on the product.
3. Give the options of the resampler, like ``radius_of_influence``, in
   ``resample_kwargs``, and the options of the writers in
   ``writer_kwargs``.  Settings are no longer passed on to the writers.
4. Move filters needing ``platform_name``, like ``covers`` and
   ``check_sunlight_coverage``, after ``load_composites``, as the platform
   name now comes from the data.
5. Remove ``FilePublisher`` and the other removed workers below.
6. Check the ``start_time`` of ``check_metadata``: a positive number now
   skips data *newer* than that, as documented.  Before, positive and
   negative numbers both skipped older data.

``satpy_cli`` reports any remaining old settings with what to do instead.

Removed features
----------------

============================================= ==============================================================
Removed                                       Instead
============================================= ==============================================================
``satpy_launcher.py``, ``-m`` test messages   pytroll-runner, with ``-m`` for a message file
``areas``, ``priority``                       A product list and a pytroll-runner per area
``subscribe_topics``, ``publish_topic``       pytroll-runner ``subscriber_config`` and ``publisher_config``
``FilePublisher``, ``extra_metadata``         pytroll-runner publishing, with ``static_metadata``
``dispatch``                                  Dispatching the published files, eg. with Trollmoves
``satpy_cli -m``, message metadata            The metadata come from the data
collection messages, fsspec ``filesystem``    Not supported by pytroll-runner 0.3
``coverage_by_collection_area``               Not supported
``sza_check``                                 ``check_sunlight_coverage``
``min_sunlight_coverage``                     ``sunlight_coverage: {min: ...}``
``use_min_area``, ``use_max_area``            ``use_coarsest_area``, ``use_finest_area``
``add_overviews``, ``decorate``               Not supported
``eager_writing``, ``early_moving``           Not supported
``call_on_done``                              Not supported
``fsspec_cache``, ``dask_distributed``        Not supported
``crash_handlers``, worker ``timeout``        Not supported; use the supervisor running pytroll-runner
SIGUSR1 traceback dump, dask profilers        Not supported
Class-based workers                           Functions, with the settings declared with ``worker``
Writing directly to ``s3://``                 ``staging_zone`` and the ``uploader``
============================================= ==============================================================
