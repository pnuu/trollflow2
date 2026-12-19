Running Trollflow2
------------------

``satpy_cli`` runs a product list once on the files given on the command
line::

  satpy_cli -p product_list.yaml -c log_config.yaml \
      --mda platform_name=NOAA-19 --mda orbit_number=12345 \
      /data/hrpt_noaa19_20240101_1200_12345.l1b

or on the files of a Posttroll message, read from a file, or from the
standard input with ``--message -``::

  satpy_cli -p product_list.yaml -c log_config.yaml --message message.txt

The metadata of the message are used in the file names and by the plugins.
More metadata can be given, or the metadata of the message overridden, with
``--mda KEY=VALUE``, which can be repeated, or as a JSON dictionary with
``-m``.  The values given with ``--mda`` are read as JSON if possible, so
that eg. ``12345`` is a number and ``true`` a boolean, as datetimes if they
are in ISO format, such as ``20240101T120000``, and as strings otherwise.
``start_time``, ``end_time``, ``sensor`` and ``platform_name`` are taken from
the data when they are not given, see :doc:`plugins`.  The files of
``file``, ``dataset`` and ``collection`` messages are read, and files on
remote filesystems are opened with fsspec when the message describes the
``filesystem``.

For every file produced nominally, ``satpy_cli`` writes a message about it,
as JSON, on a line of its own::

  Output message : {"topic": "/image/euro4/overview", "type": "file", "data": {"uri": "/data/out/...", ...}}

The data of the message are the metadata of the input, the ``extra_metadata``
of the format, and the ``uri``, ``uid``, ``product``, ``productname``,
``area``, ``areaname`` and ``format`` of the file, with the area coverage
when it was computed.  The topic is composed from ``publish_topic`` of the
product list, and is ``null`` when it isn't set.  For every item in the
``dispatch`` of a format, a ``dispatch`` message is written too.

If any of the produced files is missing or empty, ``satpy_cli`` exits with
a non-zero exit code.

To see what the processing is doing, send SIGUSR1 to the ``satpy_cli``
process.  The tracebacks of all its threads are then written to stderr.

Processing incoming messages
++++++++++++++++++++++++++++

To process incoming Posttroll messages and to publish the messages about the
produced files, ``satpy_cli`` is run with
`pytroll-runner <https://github.com/pytroll/pytroll-runner>`_::

  pytroll-runner runner.yaml -l runner_log_config.yaml

pytroll-runner runs ``satpy_cli`` in a new process for every message, with
the whole message on its standard input, and publishes the messages
``satpy_cli`` writes.  See ``examples/runner.yaml`` in the trollflow2 source
tree for a complete configuration.

Each product list configures a single area, so run a pytroll-runner for
each area.  The areas are then processed in parallel, each in its own
process, and the products of an area are published as soon as they are
ready.

pytroll-runner can be stopped gracefully by sending it SIGTERM.  It then
stops receiving messages, and exits once the processing already running has
completed.

pytroll-runner logs everything ``satpy_cli`` writes to stdout and stderr at
DEBUG level.  To avoid logging the same messages twice, configure either
``satpy_cli`` (``-c``) or pytroll-runner (``-l``) to log to a file, not both.

Required pytroll-runner features
++++++++++++++++++++++++++++++++

Running Trollflow2 with pytroll-runner relies on features that no release of
pytroll-runner has yet:

- ``collection`` messages are processed, in addition to ``file`` and
  ``dataset`` messages.
- With ``message: stdin`` in the ``script`` section, the whole message is
  written to the standard input of the command, in the Posttroll message
  format, instead of the files of the message being appended to the command.
- With ``output_messages_log_regex`` in the ``publisher_config``, every
  match in the output of the command is a JSON object with the ``topic``,
  ``type`` and ``data`` of a message, and is published as a message of its
  own, as soon as it is written.  The ``topic`` of the configuration is used
  when the topic is ``null``, the ``static_metadata`` are added to the data
  of ``file`` messages, and datetimes in ISO format are read as datetimes.
- On SIGTERM, pytroll-runner stops receiving messages, waits for the
  commands already running to finish, and exits.

.. automodule:: trollflow2.cli
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: trollflow2.launcher
    :members:
    :undoc-members:
    :show-inheritance:
