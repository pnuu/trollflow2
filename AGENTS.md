# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Common commands

Run the tests (from the repo root):

```
pytest trollflow2/tests
```

Single file / single test:

```
pytest trollflow2/tests/test_launcher.py
pytest trollflow2/tests/test_trollflow2.py::TestSaveDatasets::test_save_datasets
```

Lint (ruff is the sole linter, configured in `pyproject.toml`; line length 120):

```
ruff check .
```

Pre-commit hooks (ruff + trailing-whitespace + end-of-file-fixer + isort) run via `pre-commit run --all-files`.

The CI environment is a conda env built from `continuous_integration/environment.yaml`; install for editable dev with `pip install --no-deps -e .` after the conda env is active. Python 3.12+ is required (declared in `pyproject.toml`), CI tests 3.12/3.13/3.14.

## Entry points

Two console scripts are declared in `pyproject.toml`:

- `satpy_launcher.py` → `trollflow2.satpy_launcher:main`. This is the daemon: it creates a `pytroll-runner` configuration from its command line and the product list and runs pytroll-runner, which listens on Posttroll topics and runs `satpy_cli` in a new process for each incoming file/dataset/collection message.
- `satpy_cli` → `trollflow2.cli:cli`. Runs the product list once, either against input files and metadata supplied on the command line (reprocessing, dask profiler flags) or against a whole Posttroll message read with `--message <file>` (`-` for stdin, as the daemon gives it). Exits non-zero if any produced file is missing or empty.

This branch assumes a pytroll-runner without the limits of 0.3.x; the features relied on are listed in `doc/source/launcher.rst` ("Required pytroll-runner features").

All processing happens in `satpy_cli`, in the `process_files` → `file_list_to_jobs` → `process_jobs` pipeline inside `trollflow2/launcher.py`.

## Architecture

Trollflow2 is a **YAML-configured pipeline runner around Satpy**. The user writes a *product list* (see `examples/pl.yaml`); the launcher turns each incoming Posttroll message into one or more *jobs* and pushes each job through an ordered list of *worker* callables (the "plugins").

### The run loop (`trollflow2/satpy_launcher.py`, `trollflow2/cli.py`, `trollflow2/launcher.py`)

1. `satpy_launcher.launch` turns the command line (topics or `product_list.subscribe_topics`, `-n`, `-a`) and the product list (`runner_workers`, default 1) into a pytroll-runner config dict (`create_runner_config`) and calls `pytroll_runner.run_and_publish(config, test_message_file)`. pytroll-runner subscribes, accepts `collection` messages too, starts one `satpy_cli` **subprocess** per message (which prevents memory buildup between scenes), and stops gracefully on SIGTERM. There is no `publisher_config`: `FilePublisher` publishes.
2. The command is the argument list `python -m trollflow2.cli -p <product list> [-c <log config>] --message -` with `message: stdin`, so pytroll-runner writes the whole message to the child's stdin. `satpy_cli` parses it (`read_message`) and gets the input files with `launcher.extract_filenames`, which also builds fsspec `FSFile`s when the message has a `filesystem`.
3. `process_files` reads and expands the YAML product list with `UnsafeLoader` (custom `!tuple` constructor + `expand()` to deep-copy YAML aliases so per-area mutations don't leak), optionally creates a dask distributed client from `dask_distributed.class`/`settings`, then calls `file_list_to_jobs` and `process_jobs`.
4. `file_list_to_jobs` fans a message out **by area priority** (each `areas.<area>.priority` value, default 999). Areas that share a priority are grouped into one job dict; lower numbers run first. Each priority group produces a *job dict* containing `input_filenames`, `input_mda`, and a scoped `product_list` (only that priority's areas).
5. `process_jobs` walks the `workers:` list and calls each worker's `fun(job, **kwargs)` in order, threading the same `job` dict through the whole chain. If a worker raises `AbortProcessing`, the remaining workers for that priority are skipped but processing continues with the next priority. A per-worker `timeout` (seconds) is enforced with `SIGALRM`.
6. After `process_files`, `satpy_cli` calls `check_results`, which drains the `produced_files` queue (a plain `queue.Queue`) and checks each URI (local file via `os.path.getsize`, `s3://` via `trollflow2.plugins.s3.check_s3_file`). Empty or missing files become errors and a non-zero exit code. pytroll-runner ignores the exit code, so all error reporting happens in `satpy_cli` itself.

### Worker (plugin) contract (`trollflow2/plugins/__init__.py`)

- Workers are either bare functions `fun(job, **kwargs)` **or** classes with `__call__(self, job)`. Class-based plugins that need constructor arguments must implement `__setstate__` because they are instantiated by YAML via `!!python/object:...`. If a plugin has a `stop()` method, `process_files` calls it during cleanup.
- Workers communicate exclusively via mutation of the `job` dict. Typical keys added along the way: `scene` (created by `create_scene`), `resampled_scenes` (by `resample`, keyed by area name), `processing_priority`, `produced_files`.
- **Ordering matters.** A reasonable default chain is `create_scene → load_composites → resample → save_datasets → FilePublisher`; auxiliary filters (`covers`, `check_metadata`, `metadata_alias`, `sza_check`, `check_sunlight_coverage`, `check_valid_data_fraction`) are inserted where they can short-circuit the earliest, and `add_overviews` runs between `save_datasets` and `FilePublisher`.
- Most plugin configuration is read from the product list through `_get_plugin_conf` / `get_config_value` in `dict_tools.py`, which does a **hierarchical lookup**: it walks up the dpath from the most specific level (product → area → product_list root → `/common/`) and returns the first hit. This is why the same option (e.g. `resampler`, `output_dir`, `fname_pattern`) can be set at any level and be overridden further down.
- `plist_iter(product_list, level=…)` is the standard iterator over the product list; `level='area'` yields once per area, `level='product'` once per (area, product), and the default yields once per (area, product, format). Each yield is `(flattened_config, local_config)` where `flattened_config` has inherited all parent-level keys.

### Save + publish

- `save_datasets` collects delayed Satpy write results, optionally writes through `staging_zone`/`use_tmp_file` (via the `prepared_filename` context and the `renamed_files` post-rename context), computes them together with `satpy.writers.compute_writer_results`, and pushes the final filenames onto `job['produced_files']` (a `queue.Queue`). `call_on_done` callbacks (`callback_log`, `callback_move`, `callback_close`) can be wired for post-write actions; `early_moving: True` moves files as each writer finishes rather than after the whole scene.
- `FilePublisher` (class-based worker) publishes a Posttroll `file` message per produced file, composing the topic from `publish_topic` using `trollsift.compose`, and additionally emits `dispatch` messages for each entry in `formats[*].dispatch`.

### Logging

`trollflow2.logging.logging_on` configures logging from a dict config (default `DEFAULT_LOG_CONFIG`), keeping handlers already on the root logger (pytest's caplog). The launcher passes its `-c` log config on to `satpy_cli`, which logs by itself. pytroll-runner captures the subprocess's stdout/stderr and logs each line at DEBUG on the `pytroll-runner` logger; `_pass_through_child_output` writes those lines to the launcher's stderr as-is, so console logs aren't formatted twice.

### Subprocess signalling

- Send `SIGTERM` to the launcher to stop accepting new messages; pytroll-runner exits once the running processing has completed.
- Send `SIGUSR1` to a running `satpy_cli` (`python -m trollflow2.cli`) process to dump all thread tracebacks to stderr (`faulthandler`).

## Testing notes

- Tests live in `trollflow2/tests/`. `test_trollflow2.py` covers plugins, `test_launcher.py` covers job creation, the worker loop and YAML handling, `test_satpy_launcher.py` covers the pytroll-runner configuration (pytroll-runner itself is mocked) and runs the command in a subprocess with a message on stdin, as pytroll-runner would, `test_logging.py` covers the logging setup, `test_s3_plugins.py` covers the S3 helpers, `test_cli.py` covers the one-shot CLI.
- Ruff is configured to allow `assert` in tests (`per-file-ignores` in `pyproject.toml`).
- The test env pulls `pytroll-schedule`, `s3fs`, `netcdf4`, `bokeh`, `rasterio` in addition to the runtime deps — several plugins import these lazily and their tests will skip / error without them.
