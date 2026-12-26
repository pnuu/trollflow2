.. Trollflow2 documentation master file

Welcome to Trollflow2's documentation!
======================================

Trollflow2 runs a Satpy product generation chain, configured in a product
list, on a set of satellite data files.  To process the data of incoming
Posttroll messages and to publish the produced files, it is run with
`pytroll-runner <https://github.com/pytroll/pytroll-runner>`_.

.. toctree::
   :maxdepth: 2
   :caption: Contents:

   running
   product_list
   plugins
   logging
   migration

Trollflow2 is run in Linux.  Other systems might work, but the tests are not
run on them.

Indices and tables
==================

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
