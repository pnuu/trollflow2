Running Trollflow2
------------------

``satpy_cli`` runs a product list once on the files given on the command
line::

  satpy_cli -p product_list.yaml -c log_config.yaml \
      --mda platform_name=NOAA-19 --mda orbit_number=12345 \
      /data/hrpt_noaa19_20240101_1200_12345.l1b

The metadata used in the file names and by the plugins is given with
``--mda KEY=VALUE``, which can be repeated, or as a JSON dictionary with
``-m``.  The values given with ``--mda`` are read as JSON if possible, so
that eg. ``12345`` is a number and ``true`` a boolean, as datetimes if they
are in ISO format, such as ``20240101T120000``, and as strings otherwise.
``start_time``, ``end_time``, ``sensor`` and ``platform_name`` are taken from
the data when they are not given, see :doc:`plugins`.

For every file produced nominally, ``satpy_cli`` prints a line::

  Written output file : /data/out/20240101_1200_NOAA-19_overview.tif

If any of the produced files is missing or empty, ``satpy_cli`` exits with
a non-zero exit code.

To see what the processing is doing, send SIGUSR1 to the ``satpy_cli``
process.  The tracebacks of all its threads are then written to stderr.

Processing incoming messages
++++++++++++++++++++++++++++

To process the data of incoming Posttroll messages and to publish the
produced files, ``satpy_cli`` is run with
`pytroll-runner <https://github.com/pytroll/pytroll-runner>`_::

  pytroll-runner runner.yaml -l runner_log_config.yaml

pytroll-runner runs the command of its configuration in a new process for
every ``file`` or ``dataset`` message, with the files of the message
appended to it.  Metadata of the message are given to ``satpy_cli`` by
adding ``--mda KEY={key}`` to the command, which pytroll-runner fills in
with ``str.format``.  pytroll-runner then publishes the files
``satpy_cli`` reports, by matching the ``Written output file`` lines with
``output_files_log_regex``.  See ``examples/runner.yaml`` in the
trollflow2 source tree for a complete configuration.

Each product list configures a single area, so run a pytroll-runner for
each area.  The areas are then processed in parallel, each in its own
process, and the products of an area are published as soon as they are
ready.

Mind the following when configuring pytroll-runner:

- The command is split on whitespace, so neither the paths in it nor the
  values filled in from the messages can contain whitespace.  Format times
  in a compact ISO format, eg. ``--mda start_time={start_time:%Y%m%dT%H%M%S}``.
- A message missing any of the keys used in the command stops pytroll-runner
  altogether, so only use keys that are in every message.
- ``collection`` messages are not processed, and remote files described with
  a ``filesystem`` in the message can't be read.  Whether a plain remote URI,
  such as ``s3://``, can be read depends on the Satpy reader.
- One message is published for each processed message: a ``file`` message
  for a single produced file, and a ``dataset`` message for several.  The
  messages have the metadata of the incoming message, and the
  ``static_metadata`` of the configuration, but no product specific metadata.
- pytroll-runner logs everything ``satpy_cli`` writes to stdout and stderr
  at DEBUG level.  To avoid logging the same messages twice, configure
  either ``satpy_cli`` (``-c``) or pytroll-runner (``-l``) to log to a file,
  not both.

.. automodule:: trollflow2.cli
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: trollflow2.launcher
    :members:
    :undoc-members:
    :show-inheritance:
