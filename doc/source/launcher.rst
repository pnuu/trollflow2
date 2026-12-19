The launcher
------------

``satpy_launcher.py`` listens to Posttroll messages and runs the product list
on the files of each ``file``, ``dataset`` or ``collection`` message.
Listening to the messages and starting the processing is done with
`pytroll-runner <https://github.com/pytroll/pytroll-runner>`_: every message
is processed by ``satpy_cli`` in a separate process, so that no memory builds
up between the scenes.  The whole message is passed to ``satpy_cli`` on its
standard input, and ``satpy_cli`` reads the input files and the metadata from
it.  The produced files are published by the ``FilePublisher`` worker of the
product list.

The topics to listen to are given on the command line, or with
``subscribe_topics`` in the product list.  By default the messages are
processed one at a time.  To process several messages at the same time, set
``runner_workers`` in the ``product_list`` section of the product list.

It is possible to disable Posttroll Nameserver usage for the incoming
messages by starting ``satpy_launcher.py`` with command-line arguments
``-n False -a tcp://<ip-or-hostname>:<port>``, where ``<port>`` is the
message publisher. Multiple publisher addresses can be given by supplying
them with additional ``-a`` switches.

Messages can also be processed offline from a file with one message per line,
by giving the file with the ``-m`` switch.

The Trollflow2 process can be terminated gracefully by sending SIGTERM
to it, eg. by ``kill -SIGTERM <pid>`` where ``<pid>`` is the
process ID number of ``satpy_launcher.py``.  After this no new messages will
be accepted, and Trollflow2 exits once the processing already running has
completed.

To see what the processing is doing, send SIGUSR1 to the ``satpy_cli``
process (shown as ``python -m trollflow2.cli`` in the process list).  The
tracebacks of all its threads are then written to the log output.

Running pytroll-runner directly
+++++++++++++++++++++++++++++++

``satpy_launcher.py`` only creates a pytroll-runner configuration from its
command line options and the product list.  The same can be written as a
pytroll-runner configuration file and run with ``pytroll-runner``::

  subscriber_config:
    topics:
      - /segment/avhrr/1b
  script:
    command: [satpy_cli, -p, /etc/trollflow2/pl.yaml, -c, /etc/trollflow2/log_config.yaml, --message, "-"]
    workers: 1
    message: stdin

There is no ``publisher_config``, as ``FilePublisher`` publishes the produced
files.

Required pytroll-runner features
++++++++++++++++++++++++++++++++

The launcher relies on pytroll-runner features that no release has yet:

- ``collection`` messages are processed, in addition to ``file`` and
  ``dataset`` messages.
- With ``message: stdin`` in the ``script`` section, the whole message is
  written to the standard input of the command, in the Posttroll message
  format, instead of the files of the message being appended to the command.
- The ``command`` can be given as a list of arguments, which is run as-is,
  without formatting or splitting it.
- On SIGTERM, pytroll-runner stops receiving messages, waits for the commands
  already running to finish, and exits.
- ``publisher_config`` is optional, and ``run_and_publish`` accepts the
  configuration as a dictionary as well as a file name.

.. automodule:: trollflow2.satpy_launcher
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: trollflow2.launcher
    :members:
    :undoc-members:
    :show-inheritance:
