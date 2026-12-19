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

This module reads a product list, turns it and a set of input files into a
job, runs the configured workers on it, and creates the messages about the
produced files. Listening to messages, starting a separate process for each
of them and publishing the created messages is left to `pytroll-runner`,
which runs `satpy_cli` for each message.
"""

import ast
import copy
import gc
import logging
import os
import re
import signal
import traceback
from contextlib import suppress
from datetime import datetime
from queue import Empty
from urllib.parse import urlparse, urlsplit, urlunsplit

import yaml
from trollsift import compose
from yaml import SafeLoader, UnsafeLoader

from trollflow2.dict_tools import DEFAULT_FORMATS, gen_dict_extract, plist_iter
from trollflow2.plugins import AbortProcessing

logger = logging.getLogger(__name__)
# The top-level items of a product list that are not settings of the products
SECTIONS = ("area", "products", "workers", "dask_distributed", "crash_handlers")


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


def check_results(produced_files, start_time: datetime):
    """Make sure the composites have been saved.

    Returns:
        The list of the files that were produced nominally, and whether an
        error was detected.
    """
    end_time = datetime.now()
    nominal_files = []
    error_detected = False
    while True:
        try:
            saved_file = produced_files.get(block=False)
        except Empty:
            break
        try:
            failed = _check_file(saved_file)
        except FileNotFoundError:
            logger.error("Missing file: %s", saved_file)
            failed = True
        except NotImplementedError as err:
            logger.error(err)
            failed = True
        if failed:
            error_detected = True
        else:
            nominal_files.append(saved_file)
    if not error_detected:
        elapsed = end_time - start_time
        logger.info(f'All {len(nominal_files):d} files produced nominally in '
                    f"{elapsed!s}", extra={"time": elapsed})
    return nominal_files, error_detected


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


def create_output_messages(job, nominal_files):
    """Create the messages about the *nominal_files* produced in *job*.

    A `file` message is created for every produced file, and a `dispatch`
    message for every item in the ``dispatch`` of its format. The topic is
    composed from ``publish_topic``, and is None if it isn't configured.

    Returns:
        A list of messages, as dictionaries with the items ``topic``, ``type``
        and ``data``.
    """
    mda = job['input_mda'].copy()
    mda.pop('dataset', None)
    mda.pop('collection', None)
    nominal_files = set(nominal_files)
    messages = []
    for fmat, fmat_config in plist_iter(job['product_list']['product_list'], mda):
        if fmat.get('filename') not in nominal_files:
            continue
        file_mda = _create_file_metadata(fmat, mda)
        topic = compose(fmat['publish_topic'], fmat) if 'publish_topic' in fmat else None
        messages.append({'topic': topic, 'type': 'file', 'data': file_mda})
        for dispatch_item in fmat_config.get('dispatch', []):
            messages.append({'topic': topic, 'type': 'dispatch',
                             'data': {'file_mda': file_mda,
                                      'source': fmat_config['filename'],
                                      'target': _create_dispatch_uri(dispatch_item, fmat)}})
    return messages


def _create_file_metadata(fmat, mda):
    """Create the metadata of the message about the file produced for *fmat*."""
    file_mda = mda.copy()
    file_mda.update(fmat.get('extra_metadata', {}))
    if urlparse(fmat['filename']).scheme != '':
        file_mda['uri'] = fmat['filename']
    else:
        file_mda['uri'] = os.path.abspath(fmat['filename'])
    file_mda['uid'] = os.path.basename(fmat['filename'])
    file_mda['product'] = fmat['product']
    file_mda['area'] = fmat['area']
    for key in ['productname', 'areaname', 'format', 'area_coverage_percent', 'area_sunlight_coverage_percent']:
        if key in fmat:
            file_mda[key] = fmat[key]
    return file_mda


def _create_dispatch_uri(ditem, fmat):
    """Create a uri from dispatch info."""
    path = compose(ditem['path'], fmat)
    netloc = ditem.get('hostname', '')
    return urlunsplit((ditem.get('scheme', ''), netloc, path, '', ''))


def create_job(input_filenames, config, input_mda, produced_files):
    """Create the job the workers are run on."""
    _give_every_product_its_own_formats(config['product_list'])
    return {'input_filenames': list(input_filenames),
            'input_mda': input_mda.copy(),
            'product_list': config,
            'produced_files': produced_files}


def _give_every_product_its_own_formats(product_list):
    """Resolve the `formats` of every product into the product's own config.

    `save_datasets` records the name of each file it writes in the format
    configuration it was handed, and `add_overviews` reads that filename back
    on a later pass over the product list.  That only works
    if every product owns the format dictionaries it is iterated with:

    - a `formats` inherited from the area or from the product list root is a
      single object shared by all the products below it, so the products would
      overwrite each other's filenames, and
    - the implicit default in `plist_iter` is rebuilt on every pass, so the
      filename would be dropped.

    Resolving them here, once, means `plist_iter` yields the same dictionaries
    on every later pass.
    """
    for flat_config, prod_config in plist_iter(product_list, level='product'):
        if 'formats' not in prod_config:
            prod_config['formats'] = copy.deepcopy(
                flat_config.get('formats', DEFAULT_FORMATS))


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
    """Process files.

    Returns:
        The processed job, without the scenes.
    """
    config = read_config(prod_list, Loader=UnsafeLoader)
    client = get_dask_distributed_client(config)
    try:
        config = expand(config)
        job = create_job(input_filenames, config, input_mda, produced_files)
        process_job(config["workers"], job)
        job.pop("scene", None)
        job.pop("resampled_scenes", None)
        return job
    except Exception:
        logger.exception("Process crashed")
        if "crash_handlers" in config:
            trace = traceback.format_exc()
            for hand in config['crash_handlers']['handlers']:
                hand['fun'](config['crash_handlers']['config'], trace)
        raise
    finally:
        # Remove config and run garbage collection so all remaining
        # references to the workers are removed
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


def process_job(workers, job):
    """Run the *workers* on the *job*, in order."""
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
    return to_internal_config(config)


def to_internal_config(config):
    """Convert a product list to the structure the workers work on.

    A product list configures the products of a single area::

        area: euron1
        reader: avhrr_l1b_aapp
        fname_pattern: "{start_time:%Y%m%d_%H%M}_{platform_name}_{product}.{format}"
        products:
          overview:
            formats:
              - format: tif
                writer: geotiff
        workers:
          - fun: !!python/name:trollflow2.plugins.create_scene

    The area is saved in satellite projection when it is `null`. Every
    top-level item other than those in `SECTIONS` is a setting shared by all
    the products, which can be overridden per product and per format.

    The workers look the settings up from the hierarchy ``product_list`` →
    ``areas`` → area → ``products`` → product → ``formats``, so the product
    list is converted to that, with the shared settings on the
    ``product_list`` level. The nameless area, which YAML parses to `None`,
    is named ``"None"``, as the workers identify the areas by their name as
    a string.
    """
    if not isinstance(config, dict):
        raise ValueError("The product list is not a mapping.")
    if "product_list" in config:
        raise ValueError(
            "The product list is in the old format, with several areas under "
            "'product_list'. Configure each area in a product list of its own, "
            "see the documentation on migrating product lists.")
    missing = [section for section in ("area", "products", "workers") if section not in config]
    if missing:
        raise ValueError(f"The product list is missing {', '.join(missing)}.")
    area = config["area"]
    if isinstance(area, (list, tuple, dict)):
        raise ValueError(f"A product list configures exactly one area, got {area!r}.")
    settings = {key: value for key, value in config.items() if key not in SECTIONS}
    settings["areas"] = {str(area): {"products": config["products"]}}
    internal = {"product_list": settings, "workers": config["workers"]}
    for section in ("dask_distributed", "crash_handlers"):
        if section in config:
            internal[section] = config[section]
    return internal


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
