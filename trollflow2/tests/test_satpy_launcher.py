"""Tests for the satpy launcher, running the processing with pytroll-runner."""

import datetime as dt
import io
import json
import logging
import os
import subprocess
import sys
from unittest import mock

from posttroll.message import Message

from trollflow2.satpy_launcher import (_ChildOutputHandler,
                                       create_command, create_runner_config,
                                       launch, parse_args)

START_TIME = dt.datetime(2022, 2, 2, 11, 22)


def test_argparse_nameserver_is_false():
    """Test that "-n false" sets nameserver as False."""
    res = parse_args(["-n", "false", "product_list.yaml"])
    assert res["nameserver"] is False


def test_create_command():
    """Test creating the command for pytroll-runner."""
    assert create_command("/etc/my pl.yaml", "/etc/log.yaml") == [
        sys.executable, "-m", "trollflow2.cli", "-p", "/etc/my pl.yaml", "-c", "/etc/log.yaml", "--message", "-"]


def test_create_command_without_log_config():
    """Test creating the command for pytroll-runner without a log config."""
    assert create_command("/etc/pl.yaml") == [
        sys.executable, "-m", "trollflow2.cli", "-p", "/etc/pl.yaml", "--message", "-"]


def test_runner_config_topics_from_product_list():
    """Test that the topics are read from the product list if not given on the command line."""
    args = parse_args(["-n", "false", "-a", "tcp://127.0.0.1:12345", "product_list.yaml"])
    config = create_runner_config(args, {"subscribe_topics": ["/topic1", "/topic2"], "runner_workers": "3"})
    assert config["subscriber_config"]["topics"] == ["/topic1", "/topic2"]
    assert config["subscriber_config"]["nameserver"] is False
    assert config["subscriber_config"]["addresses"] == ["tcp://127.0.0.1:12345"]
    assert config["script"] == {"command": create_command("product_list.yaml"), "workers": 3, "message": "stdin"}
    assert "publisher_config" not in config


def test_runner_config_topics_from_command_line():
    """Test that the topics given on the command line take precedence."""
    args = parse_args(["-c", "log.yaml", "/topic3", "product_list.yaml"])
    config = create_runner_config(args, {"subscribe_topics": ["/topic1", "/topic2"]})
    assert config["subscriber_config"]["topics"] == ["/topic3"]
    assert config["subscriber_config"]["nameserver"] == "localhost"
    assert config["subscriber_config"]["addresses"] is None
    assert config["script"] == {"command": create_command("product_list.yaml", "log.yaml"),
                                "workers": 1, "message": "stdin"}


def test_child_output_is_passed_through_as_is():
    """Test that the output of the child processes is written without extra formatting."""
    stream = io.StringIO()
    handler = _ChildOutputHandler(stream)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    runner_logger = logging.getLogger("test-pytroll-runner")
    runner_logger.propagate = False
    runner_logger.setLevel(logging.DEBUG)
    runner_logger.addHandler(handler)
    try:
        runner_logger.debug("  [INFO: 2022-02-02 trollflow2] Creating scene")
        runner_logger.info("Start running command satpy_cli on files ['/data/file1']")
    finally:
        runner_logger.removeHandler(handler)
    assert stream.getvalue() == "[INFO: 2022-02-02 trollflow2] Creating scene\n"


def test_launch_runs_pytroll_runner(tmp_path):
    """Test that the launcher hands the configuration and the test messages to pytroll-runner."""
    config_file = tmp_path / "trollflow2.yaml"
    config_file.write_text(_create_product_list(tmp_path / "proof.json"))
    with mock.patch("trollflow2.satpy_launcher.run_and_publish") as run_and_publish:
        launch(["-m", "messages.txt", "/topic", os.fspath(config_file)])
    run_and_publish.assert_called_once()
    config, message_file = run_and_publish.call_args[0]
    assert config["script"]["command"] == create_command(os.fspath(config_file))
    assert config["subscriber_config"]["topics"] == ["/topic"]
    assert message_file == "messages.txt"


def _create_product_list(proof_file):
    return f"""
proof_file: {proof_file}
product_list:
  areas:
    test_area:
      products:
        test_product: {{}}

workers:
  - fun: !!python/name:trollflow2.tests.test_satpy_launcher.proof_worker
"""


def test_command_processes_the_message_from_stdin(tmp_path):
    """Test that the command processes the message it is given on stdin, in a separate process.

    This is how pytroll-runner runs the command.
    """
    proof_file = tmp_path / "proof.json"
    config_file = tmp_path / "trollflow2.yaml"
    config_file.write_text(_create_product_list(proof_file))
    msg = Message("/my/topic", atype="collection", data={
        "collection": [{"dataset": [{"uri": "/data/file1"}]}, {"dataset": [{"uri": "/data/file2"}]}],
        "start_time": START_TIME, "platform_name": "sat1"})

    proc = subprocess.run(create_command(os.fspath(config_file)), input=str(msg), text=True,  # noqa: S603
                          capture_output=True, check=False)

    assert proc.returncode == 0, proc.stderr
    proof = json.loads(proof_file.read_text())
    assert proof["pid"] != os.getpid()
    assert proof["input_filenames"] == ["/data/file1", "/data/file2"]
    assert proof["platform_name"] == "sat1"
    assert proof["start_time"] == START_TIME.isoformat()
    assert "Starting Satpy." in proc.stderr


def proof_worker(job, **kwargs):
    """A worker that proves it ran by writing what it got to a file."""
    with open(job["product_list"]["proof_file"], "w") as fd:
        json.dump({"pid": os.getpid(),
                   "input_filenames": job["input_filenames"],
                   "platform_name": job["input_mda"]["platform_name"],
                   "start_time": job["input_mda"]["start_time"].isoformat()}, fd)
