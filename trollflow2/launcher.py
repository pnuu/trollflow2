#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright (c) 2019 Pytroll developers
#
# Author(s):
#
#   Martin Raspaud <martin.raspaud@smhi.se>
#   Panu Lahtinen <pnuu+git@iki.fi>
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>
"""The launcher module.

This module turns a product list and a set of input files into jobs, and runs
the configured workers on them. Listening to messages and starting a separate
process for each of them is left to `pytroll-runner`, see
`trollflow2.satpy_launcher`.
"""

import ast
import copy
import gc
import logging
import os
import re
import signal
import traceback
from collections import OrderedDict
from contextlib import suppress
from datetime import datetime
from queue import Empty
from urllib.parse import urlsplit

import yaml
from yaml import SafeLoader, UnsafeLoader

from trollflow2.dict_tools import (DEFAULT_FORMATS, gen_dict_extract,
                                   plist_iter)
from trollflow2.plugins import AbortProcessing

logger = logging.getLogger(__name__)
DEFAULT_PRIORITY = 999
VALID_MESSAGE_TYPES = ("file", "dataset", "collection")


def tuple_constructor(loader, node):
    """Construct a tuple."""
    def parse_tup_el(el):
        return ast.literal_eval(el.strip())
    value = loader.construct_scalar(node)
    tup_elements = value[1:-1].split(',')
    if tup_elements[-1] == '':
        tup_elements.pop(-1)
    tup = tuple((parse_tup_el(el) for el in tup_elements))
    return tup


tuple_regex = r'\( *([\w.]+|"[\w\s.]*") *(, *([\w.]+|"[\w\s.]*") *)*((, *([\w.]+|"[\w\s.]*") *)|(, *))\)'
yaml.add_constructor(u'!tuple', tuple_constructor, UnsafeLoader)
yaml.add_implicit_resolver(u'!tuple', re.compile(tuple_regex), None, UnsafeLoader)


def check_results(produced_files, start_time: datetime, exitcode: int):
    """Make sure the composites have been saved.

    Returns:
        True if an error was detected, False otherwise.
    """
    end_time = datetime.now()
    error_detected = False
    try:
        qsize = produced_files.qsize()
    except NotImplementedError:  # MacOS
        qsize = None
    while True:
        try:
            saved_file = produced_files.get(block=False)
            try:
                error_detected = _check_file(saved_file)
            except FileNotFoundError:
                logger.error("Missing file: %s", saved_file)
                error_detected = True
            except NotImplementedError as err:
                logger.error(err)
                error_detected = True
            if error_detected:
                break
        except Empty:
            break
    if exitcode != 0:
        error_detected = True
        if exitcode < 0:
            logger.error('Process killed with signal %d', -exitcode)
        else:
            logger.critical('Process crashed with exit code %d', exitcode)
    if not error_detected:
        elapsed = end_time - start_time
        if qsize is not None:
            logger.info(f'All {qsize:d} files produced nominally in '
                        f"{elapsed!s}", extra={"time": elapsed})
        else:
            logger.info(f'All files produced nominally in '
                        f"{elapsed!s}", extra={"time": elapsed})
    return error_detected


def _check_file(saved_file):
    file_scheme = urlsplit(saved_file).scheme
    if file_scheme in ('', 'file'):
        return _check_local_file(saved_file)
    if file_scheme == 's3':
        from trollflow2.plugins.s3 import check_s3_file
        return check_s3_file(saved_file)
    raise NotImplementedError("File check not impleneted for remote filesystem %s" % file_scheme)


def _check_local_file(saved_file):
    if os.path.getsize(saved_file) == 0:
        logger.error("Empty file detected: %s", saved_file)
        return True
    return False


def get_area_priorities(product_list):
    """Get processing priorities and names for areas."""
    priorities = {}
    plist = product_list['product_list']['areas']
    for area in plist.keys():
        prio = plist[area].get('priority', DEFAULT_PRIORITY)
        if prio is None:
            prio = DEFAULT_PRIORITY
        if prio not in priorities:
            priorities[prio] = [area]
        else:
            priorities[prio].append(area)

    return priorities


def message_to_jobs(msg, product_list):
    """Convert a posttroll message *msg* to a list of jobs given a *product_list*."""
    input_filenames = extract_filenames(msg.data)
    input_mda = msg.data
    return file_list_to_jobs(input_filenames, product_list, input_mda)


def file_list_to_jobs(input_filenames, product_list, input_mda):
    """Convert a file list to jobs."""
    _give_every_product_its_own_formats(product_list['product_list'])
    jobs = OrderedDict()
    priorities = get_area_priorities(product_list)
    # TODO: check the uri is accessible from the current host.
    for prio, areas in priorities.items():
        jobs[prio] = OrderedDict()
        jobs[prio]['input_filenames'] = input_filenames.copy()
        jobs[prio]['input_mda'] = input_mda.copy()
        jobs[prio]['product_list'] = {}
        for section in product_list:
            if section == 'product_list':
                if section not in jobs[prio]['product_list']:
                    jobs[prio]['product_list'][section] = OrderedDict(product_list[section].copy())
                    del jobs[prio]['product_list'][section]['areas']
                    jobs[prio]['product_list'][section]['areas'] = OrderedDict()
                for area in areas:
                    jobs[prio]['product_list'][section]['areas'][area] = product_list[section]['areas'][area]
            else:
                jobs[prio]['product_list'][section] = product_list[section]
    return jobs


def _give_every_product_its_own_formats(product_list):
    """Resolve the `formats` of every product into the product's own config.

    `save_datasets` records the name of each file it writes in the format
    configuration it was handed, and `add_overviews` and `FilePublisher` read
    that filename back on a later pass over the product list.  That only works
    if every product owns the format dictionaries it is iterated with:

    - a `formats` inherited from the area or from the product list root is a
      single object shared by all the products below it, so the products would
      overwrite each other's filenames, and
    - the implicit default in `plist_iter` is rebuilt on every pass, so the
      filename would be dropped and the product silently never published.

    Resolving them here, once, means `plist_iter` yields the same dictionaries
    on every later pass.
    """
    for flat_config, prod_config in plist_iter(product_list, level='product'):
        if 'formats' not in prod_config:
            prod_config['formats'] = copy.deepcopy(
                flat_config.get('formats', DEFAULT_FORMATS))


def extract_filenames(mda):
    """Extract the filenames from message metadata *mda*.

    If the metadata contains a `filesystem` item, use fsspec to decode it.
    """
    filesystems = list(gen_dict_extract(mda, 'filesystem'))
    if filesystems:
        filenames = [filename for filename in gen_dict_extract(mda, 'path')]
        if not filenames:
            filenames = [filename for filename in gen_dict_extract(mda, 'uid')]
        to_open = _create_fs_files(filenames, filesystems)
    else:
        to_open = [uri for uri in gen_dict_extract(mda, 'uri')]

    return to_open


def _create_fs_files(filenames, filesystems):
    """Create FSFile instances when filesystem is provided."""
    import json

    from fsspec.spec import AbstractFileSystem
    from satpy.readers import FSFile
    fsfiles = [FSFile(filename, AbstractFileSystem.from_json(json.dumps(filesystem)))
               for filename, filesystem in zip(filenames, filesystems)]
    return fsfiles


def expand(yml):
    """Expand a yaml config so that aliases are copied.

    PFE http://disq.us/p/1tdbxgx
    """
    if isinstance(yml, dict):
        for key, value in yml.items():
            if isinstance(value, dict):
                expand(value)
                yml[key] = copy.deepcopy(yml[key])
    return yml


def get_dask_distributed_client(config):
    """Create Dask client if configured."""
    client = None

    try:
        client_class = config["dask_distributed"]["class"]
        settings = config["dask_distributed"].get("settings", {})
        client = client_class(**settings)
        try:
            if not client.ncores():
                logger.warning("No workers available, reverting to default scheduler")
                client.close()
                client = None
        except AttributeError:
            client = None
    except OSError:
        logger.error("Scheduler not found, reverting to default scheduler")
    except KeyError:
        logger.debug("Distributed processing not configured, "
                     "using default scheduler")
    else:
        logger.debug(f"Using dask distributed client {client!s}")

    return client


def process_files(input_filenames, input_mda, prod_list, produced_files):
    """Process files."""
    config = read_config(prod_list, Loader=UnsafeLoader)
    client = get_dask_distributed_client(config)
    try:
        config = expand(config)
        jobs = file_list_to_jobs(input_filenames, config, input_mda)
        process_jobs(config["workers"], jobs, produced_files)
    except Exception:
        logger.exception("Process crashed")
        if "crash_handlers" in config:
            trace = traceback.format_exc()
            for hand in config['crash_handlers']['handlers']:
                hand['fun'](config['crash_handlers']['config'], trace)
        raise
    finally:
        # Remove config and run garbage collection so all remaining
        # references e.g. to FilePublisher should be removed
        logger.debug('Cleaning up')
        for wrk in config.get("workers", []):
            try:
                wrk['fun'].stop()
            except AttributeError:
                continue
        del config
        with suppress(AttributeError):
            client.close()
        gc.collect()


def process_jobs(workers, jobs, produced_files):
    """Process the jobs."""
    for prio in sorted(jobs.keys()):
        job = jobs[prio]
        job['processing_priority'] = prio
        job['produced_files'] = produced_files
        try:
            for wrk in workers:
                cwrk = wrk.copy()
                try:
                    if "timeout" in cwrk:
                        def _timeout_handler(signum, frame, wrk=wrk):
                            raise TimeoutError(
                                f"Timeout for {wrk['fun']!s} expired "
                                f"after {wrk['timeout']:.1f} seconds, "
                                "giving up")

                        signal.signal(signal.SIGALRM, _timeout_handler)
                        # using setitimer because it accepts floats,
                        # unlike signal.alarm
                        signal.setitimer(signal.ITIMER_REAL,
                                         cwrk.pop("timeout"))
                    cwrk.pop('fun')(job, **cwrk)
                finally:
                    # Cancel the alarm after each worker, even if the
                    # worker raised. The timeout key was already popped
                    # from the copy above, so check the original dict.
                    if "timeout" in wrk:
                        signal.setitimer(signal.ITIMER_REAL, 0)
        except AbortProcessing as err:
            logger.warning(str(err))


def read_config(fname=None, raw_string=None, Loader=SafeLoader):
    """Read the configuration file."""
    try:
        if fname:
            logger.debug(f"Reading config file {fname}")
            with open(fname) as fid:
                raw_config = fid.read()
        elif raw_string:
            raw_config = raw_string
        if not raw_config:
            raise IOError
        config = yaml.load(raw_config, Loader=Loader)
    except (IOError, yaml.YAMLError):
        # Either open() or yaml.load() failed
        logger.exception("Process crashed, check YAML file.")
        raise
    return _name_the_null_area(config)


def _name_the_null_area(config):
    """Rename an area configured as YAML null to the string ``"None"``.

    The nameless area is how a product list asks for the data to be saved in
    satellite projection.  It can be spelled ``null:``, ``~:``, ``Null:`` or
    ``NULL:``, all of which YAML parses to `None`, but the rest of trollflow2
    identifies areas by their name as a string: `resample` compares against
    ``"None"``, `get_config_value` builds dpath lookups such as
    ``/product_list/areas/None``, and the name is composed into filenames and
    published messages.  Normalise the key once, here.
    """
    try:
        areas = config['product_list']['areas']
    except (KeyError, TypeError):
        return config
    if None not in areas:
        return config
    if 'None' in areas:
        raise ValueError(
            "The product list has both an unnamed (null) area and an area "
            "named 'None'. Trollflow2 cannot tell them apart, rename one "
            "of them.")
    # Rebuilt rather than popped and re-added, so that the areas keep the
    # order they were configured in.
    renamed = {('None' if area is None else area): area_config
               for area, area_config in areas.items()}
    areas.clear()
    areas.update(renamed)
    return config


def sendmail(config, trace):
    """Send email about crashes using `sendmail`."""
    from email.mime.text import MIMEText
    from subprocess import PIPE, Popen

    email_settings = config['sendmail']
    msg = MIMEText(email_settings["header"] + "\n\n" + "\n\n" + trace)
    msg["From"] = email_settings["from"]
    msg["To"] = email_settings["to"]
    msg["Subject"] = email_settings["subject"]
    sendmail = email_settings.get("sendmail", "/usr/bin/sendmail")

    pid = Popen([sendmail, "-t", "-oi"], stdin=PIPE)
    pid.communicate(msg.as_bytes())
    pid.terminate()
