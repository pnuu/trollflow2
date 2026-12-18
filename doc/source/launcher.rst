The launcher
------------

``satpy_launcher.py`` listens to Posttroll messages and runs the product list
on the files of each ``file``, ``dataset`` or ``collection`` message.
Listening to the messages and starting the processing is done with
`pytroll-runner <https://github.com/pytroll/pytroll-runner>`_: every message
is processed by ``satpy_cli`` in a separate process, so that no memory builds
up between the scenes.  The original message is passed to ``satpy_cli``, which
reads the input files and the metadata from it.

The topics to listen to are given on the command line, or with
``subscribe_topics`` in the product list.  By default the messages are
processed one at a time.  To process several messages at the same time, set
``runner_workers`` in the ``product_list`` section of the product list.

It is possible to disable Posttroll Nameserver usage for the incoming
messages by starting ``satpy_launcher.py`` with command-line arguments
``-n False -a tcp://<host>:<port>`` where the host and port point to a
message publisher. Multiple publisher addresses can be given by supplying
them with additional ``-a`` switches.

Messages can also be processed offline from a file with one message per line,
by giving the file with the ``-m`` switch.

The paths to the product list and to the log configuration file can't contain
whitespace.

The Trollflow2 process can be terminated gracefully by sending SIGTERM
to it, eg. by ``kill -SIGTERM <pid>`` where ``<pid>`` is the
process ID number of ``satpy_launcher.py``.  After this no new messages will
be accepted, and Trollflow2 exits once the processing of the messages already
received has completed.

To see what the processing is doing, send SIGUSR1 to the ``satpy_cli``
process (shown as ``python -m trollflow2.cli`` in the process list).  The
tracebacks of all its threads are then written to the log output.

.. automodule:: trollflow2.satpy_launcher
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: trollflow2.launcher
    :members:
    :undoc-members:
    :show-inheritance:
