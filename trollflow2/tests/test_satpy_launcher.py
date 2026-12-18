"""Tests for the satpy launcher, running the processing with pytroll-runner."""

import datetime as dt
import io
import json
import logging
import os
import signal
import sys
from multiprocessing.pool import ThreadPool
from unittest import mock

import pytest
from posttroll.message import Message

from trollflow2.cli import decode_message_data
from trollflow2.satpy_launcher import (MESSAGE_DATA_KEY, _ChildOutputHandler,
                                       _get_subscriber_config, adapt_message,
                                       create_command, generate_messages,
                                       launch, parse_args)

START_TIME = dt.datetime(2022, 2, 2, 11, 22)


def test_argparse_nameserver_is_false():
    """Test that "-n false" sets nameserver as False."""
    res = parse_args(["-n", "false", "product_list.yaml"])
    assert res["nameserver"] is False


def test_create_command():
    """Test creating the command for pytroll-runner."""
    command = create_command("/etc/pl.yaml", "/etc/log.yaml", "3")
    assert command["workers"] == 3
    assert command["command"].format(**{MESSAGE_DATA_KEY: "abc"}).split() == [
        sys.executable, "-m", "trollflow2.cli", "-p", "/etc/pl.yaml", "-c", "/etc/log.yaml", "--message-data", "abc"]


def test_create_command_escapes_braces():
    """Test that braces in the paths survive pytroll-runner formatting the command."""
    command = create_command("/etc/{pl}.yaml")
    assert command["workers"] == 1
    assert "-p /etc/{pl}.yaml " in command["command"].format(**{MESSAGE_DATA_KEY: "abc"})


def test_create_command_refuses_whitespace():
    """Test that paths with whitespace are refused, as pytroll-runner splits the command on whitespace."""
    with pytest.raises(ValueError, match="whitespace"):
        create_command("/etc/my pl.yaml")


def _check_adapted(msg, expected_files):
    adapted = adapt_message(msg)
    assert adapted.type == "dataset"
    assert adapted.subject == msg.subject
    assert [item["uri"] for item in adapted.data["dataset"]] == expected_files
    assert decode_message_data(adapted.data[MESSAGE_DATA_KEY]) == msg.data
    assert set(adapted.data) == {"dataset", MESSAGE_DATA_KEY}


def test_adapt_file_message():
    """Test adapting a file message."""
    msg = Message("/topic", "file", {"uri": "/data/file1", "uid": "file1", "start_time": START_TIME})
    _check_adapted(msg, ["/data/file1"])


def test_adapt_dataset_message():
    """Test adapting a dataset message."""
    msg = Message("/topic", "dataset", {"dataset": [{"uri": "/data/file1"}, {"uri": "/data/file2"}],
                                        "start_time": START_TIME})
    _check_adapted(msg, ["/data/file1", "/data/file2"])


def test_adapt_collection_message():
    """Test that collection messages are adapted to datasets with all the files."""
    msg = Message("/topic", "collection", {"collection": [
        {"dataset": [{"uri": "/data/file1"}, {"uri": "/data/file2"}]},
        {"dataset": [{"uri": "/data/file3"}]}], "start_time": START_TIME})
    _check_adapted(msg, ["/data/file1", "/data/file2", "/data/file3"])


def test_adapt_fsspec_message_without_uri():
    """Test that file names are taken from `path` when there is no `uri`, as in `extract_filenames`."""
    msg = Message("/topic", "file", {"path": "/data/file1", "uid": "file1", "filesystem": {"protocol": "file"}})
    _check_adapted(msg, ["/data/file1"])


def test_adapt_message_skips_other_message_types():
    """Test that only the message types trollflow2 handles are passed on."""
    assert adapt_message(Message("/topic", "info", {"uri": "/data/file1"})) is None


def test_adapt_message_skips_messages_without_files(caplog):
    """Test that messages without files are skipped."""
    assert adapt_message(Message("/topic", "file", {"platform_name": "sat1"})) is None
    assert "No files found in the message" in caplog.text


def test_subscriber_config_topics_from_product_list():
    """Test that the topics are read from the product list if not given on the command line."""
    args = parse_args(["-n", "false", "-a", "tcp://127.0.0.1:12345", "product_list.yaml"])
    config = _get_subscriber_config(args, {"subscribe_topics": ["/topic1", "/topic2"]})
    assert config["topics"] == ["/topic1", "/topic2"]
    assert config["nameserver"] is False
    assert config["addresses"] == ["tcp://127.0.0.1:12345"]


def test_subscriber_config_topics_from_command_line():
    """Test that the topics given on the command line take precedence."""
    args = parse_args(["/topic3", "product_list.yaml"])
    config = _get_subscriber_config(args, {"subscribe_topics": ["/topic1", "/topic2"]})
    assert config["topics"] == ["/topic3"]
    assert config["nameserver"] == "localhost"
    assert config["addresses"] is None


def test_generate_messages_stops_on_sigterm():
    """Test that no more messages are generated after SIGTERM, when iterated outside the main thread.

    pytroll-runner iterates over the messages in a thread of its pool, where signal handlers can't be installed.
    """
    msg = Message("/topic", "file", {"uri": "/data/file1"})
    original_handler = signal.getsignal(signal.SIGTERM)
    try:
        with mock.patch("trollflow2.satpy_launcher.create_subscriber_from_dict_config") as create_sub:
            create_sub.return_value.recv.return_value = iter([None, msg, None, msg, msg])
            gen = generate_messages({"topics": ["/topic"]})
            handler = signal.getsignal(signal.SIGTERM)
            assert handler is not original_handler
            with ThreadPool(1) as pool:
                assert pool.apply(next, (gen,)) is msg
                handler(signal.SIGTERM, None)
                assert pool.apply(list, (gen,)) == []
            create_sub.return_value.close.assert_called_once()
    finally:
        signal.signal(signal.SIGTERM, original_handler)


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


def test_launch_runs_satpy_cli_in_a_subprocess(tmp_path, capfd):
    """Test that the messages are processed by satpy_cli, in a separate process, through pytroll-runner."""
    proof_file = tmp_path / "proof.json"
    config_file = tmp_path / "trollflow2.yaml"
    config_file.write_text(f"""
proof_file: {proof_file}
product_list:
  areas:
    test_area:
      products:
        test_product: {{}}

workers:
  - fun: !!python/name:trollflow2.tests.test_satpy_launcher.proof_worker
""")
    msg = Message("/my/topic", atype="collection", data={
        "collection": [{"dataset": [{"uri": "/data/file1"}]}, {"dataset": [{"uri": "/data/file2"}]}],
        "start_time": START_TIME, "platform_name": "sat1"})
    message_file = tmp_path / "message.txt"
    message_file.write_text(str(msg) + "\n")

    launch(["-m", os.fspath(message_file), os.fspath(config_file)])

    proof = json.loads(proof_file.read_text())
    assert proof["pid"] != os.getpid()
    assert proof["input_filenames"] == ["/data/file1", "/data/file2"]
    assert proof["platform_name"] == "sat1"
    assert proof["start_time"] == START_TIME.isoformat()
    assert "Starting Satpy." in capfd.readouterr().err


def proof_worker(job, **kwargs):
    """A worker that proves it ran by writing what it got to a file."""
    with open(job["product_list"]["proof_file"], "w") as fd:
        json.dump({"pid": os.getpid(),
                   "input_filenames": job["input_filenames"],
                   "platform_name": job["input_mda"]["platform_name"],
                   "start_time": job["input_mda"]["start_time"].isoformat()}, fd)
