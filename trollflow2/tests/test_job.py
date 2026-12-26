"""Tests for running the workers on a job."""

import logging

from trollflow2.job import AbortProcessing, Job, run_workers
from trollflow2.tests.utils import make_product_list

CALLS = []

WORKERS = """
workers:
  - fun: !!python/name:trollflow2.tests.test_job.first
    value: 1
  - fun: !!python/name:trollflow2.tests.test_job.second
"""


def first(job, value):
    """Record the call."""
    CALLS.append(("first", value))


def second(job):
    """Record the call."""
    CALLS.append(("second", None))


def aborting(job):
    """Abort the processing."""
    CALLS.append(("aborting", None))
    raise AbortProcessing("no thanks")


def removing(job):
    """Remove all the products."""
    CALLS.append(("removing", None))
    job.remove_product("overview", "testing")


def _run(workers):
    CALLS.clear()
    job = Job(input_files=["file1"], product_list=make_product_list(workers=workers))
    return run_workers(job), job


def test_workers_are_run_in_order_with_their_arguments():
    """Test that the workers are run in order, with their keyword arguments."""
    completed, job = _run(WORKERS)
    assert completed is True
    assert CALLS == [("first", 1), ("second", None)]
    assert list(job.products) == ["overview"]


def test_abort_processing_skips_the_remaining_workers(caplog):
    """Test that AbortProcessing skips the remaining workers."""
    completed, _job = _run("workers:\n  - fun: !!python/name:trollflow2.tests.test_job.aborting\n" +
                           WORKERS.removeprefix("\nworkers:\n"))
    assert completed is False
    assert CALLS == [("aborting", None)]
    assert "Processing stopped: no thanks" in caplog.text


def test_no_products_left_skips_the_remaining_workers(caplog):
    """Test that the processing stops when no products are left."""
    with caplog.at_level(logging.INFO):
        completed, job = _run("workers:\n  - fun: !!python/name:trollflow2.tests.test_job.removing\n" +
                              WORKERS.removeprefix("\nworkers:\n"))
    assert completed is False
    assert CALLS == [("removing", None)]
    assert job.products == {}
    assert "Removed product overview: testing" in caplog.text
    assert "No products left" in caplog.text


def test_removing_products_does_not_change_the_product_list():
    """Test that the products are removed from the job only."""
    _completed, job = _run("workers:\n  - fun: !!python/name:trollflow2.tests.test_job.removing\n")
    assert list(job.product_list.products) == ["overview"]
