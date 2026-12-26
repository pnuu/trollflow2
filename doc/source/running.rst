Running Trollflow2
==================

``satpy_cli`` runs a product list once on the files given on the command
line::

  satpy_cli -p product_list.yaml -c log_config.yaml /data/hrpt_noaa19_20240101_1200_12345.l1b

The product list is validated before anything is processed: an invalid
product list is reported with all its problems, and ``satpy_cli`` exits
with exit code 2.

For every file produced nominally, ``satpy_cli`` prints a line to stdout::

  Written output file : /data/out/20240101_1200_NOAA-19_europe_overview.tif

The exit code is:

- 0 when the processing completed, or was stopped by a worker, for example
  by a filter rejecting the data,
- 1 when the processing failed, or a produced file is missing or empty,
- 2 when the product list is invalid.

The metadata used for example in the file names come from the data:
``start_time``, ``end_time`` and ``sensor`` from the scene, and
``platform_name`` from the loaded data, see :doc:`plugins`.

Processing incoming messages
----------------------------

To process the files of incoming Posttroll messages and to publish the
produced files, ``satpy_cli`` is run with
`pytroll-runner <https://github.com/pytroll/pytroll-runner>`_::

  pytroll-runner runner.yaml -l runner_log_config.yaml

pytroll-runner runs the command of its configuration in a new process for
every ``file`` or ``dataset`` message, with the files of the message
appended to it, and publishes the files ``satpy_cli`` printed, matching
them with ``output_files_log_regex``:

.. literalinclude:: ../../examples/runner.yaml
   :language: yaml

Each product list configures a single area, so run a pytroll-runner for
each area.  The areas are then processed in parallel, each in its own
process, and the products of an area are published as soon as they are
ready.

Mind the following when configuring pytroll-runner:

- The command is split on whitespace, so the paths in it can't contain
  whitespace.
- ``collection`` messages are not processed, and remote files described with
  a ``filesystem`` in the message can't be read.  Whether a plain remote URI,
  such as ``s3://``, can be read depends on the Satpy reader.
- One message is published for each processed message: a ``file`` message
  for a single produced file, and a ``dataset`` message for several.  The
  messages have the metadata of the incoming message and the
  ``static_metadata`` of the configuration, and the topic of the
  configuration.
- pytroll-runner logs everything ``satpy_cli`` writes to stdout and stderr
  at DEBUG level.  To avoid logging the same messages twice, configure
  either ``satpy_cli`` (``-c``) or pytroll-runner (``-l``) to log to a file,
  not both.
- pytroll-runner doesn't check the exit code of ``satpy_cli``; the failures
  are in the log.

API
---

.. automodule:: trollflow2.cli
    :members:

.. automodule:: trollflow2.job
    :members:

.. automodule:: trollflow2.results
    :members:
