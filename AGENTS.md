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

One console script is declared in `pyproject.toml`:

- `satpy_cli` → `trollflow2.cli:cli`. Runs a product list once, either on the input files given on the command line or on a whole Posttroll message read with `--message <file>` (`-` for stdin; files via `launcher.extract_filenames`, including `collection` messages and fsspec `filesystem`s). Input metadata are the message data, updated with `-m <json>` and `--mda KEY=VALUE` (repeatable). Prints `Output message : <json>` (`OUTPUT_MESSAGE_PREFIX`, JSON `{"topic", "type", "data"}`) to stdout for every file produced nominally (plus `dispatch` messages), and exits non-zero if any produced file is missing or empty.

There is no daemon in trollflow2. Listening to Posttroll messages, starting a `satpy_cli` process per message and publishing the messages `satpy_cli` prints is done by `pytroll-runner` (see `examples/runner.yaml`). This branch assumes a pytroll-runner without the limits of 0.3.x: `collection` messages, the whole message on the command's stdin (`message: stdin`), publishing every JSON message matched by `output_messages_log_regex`, and graceful exit on SIGTERM. These are listed in `doc/source/launcher.rst` ("Required pytroll-runner features").

## Architecture

Trollflow2 is a **YAML-configured pipeline runner around Satpy**. The user writes a *product list* (see `examples/pl.yaml`) configuring the products of **exactly one area**; `satpy_cli` turns it and the input files into one *job* and pushes it through an ordered list of *worker* callables (the "plugins"). Several areas means several product lists and several pytroll-runners, processing in parallel.

### The run (`trollflow2/cli.py`, `trollflow2/launcher.py`)

1. `process_files` reads the product list with `read_config` (`UnsafeLoader`, custom `!tuple` constructor for products saved together), which converts it with `to_internal_config` to the internal structure the plugins work on: `{"product_list": {<shared settings>, "areas": {<area>: {"products": ...}}}, "workers": ..., "dask_distributed": ..., "crash_handlers": ...}`. Every top-level item that isn't in `SECTIONS` is a shared setting; `area: null` becomes the area `"None"` (satellite projection). Old multi-area product lists (with a `product_list` key) are refused with a pointer to the migration docs.
2. It then `expand()`s the config (deep-copies YAML aliases so mutations don't leak), optionally creates a dask distributed client from `dask_distributed.class`/`settings`, creates the job with `create_job` and runs it with `process_job`.
3. `create_job` builds the *job dict* (`input_filenames`, `input_mda`, `product_list` (the whole internal config), `produced_files`) and gives every product its own copy of `formats`, so filenames recorded by `save_datasets` survive later passes.
4. `process_job` walks the `workers:` list and calls each worker's `fun(job, **kwargs)` in order, threading the same `job` dict through the whole chain. If a worker raises `AbortProcessing`, the remaining workers are skipped. A per-worker `timeout` (seconds) is enforced with `SIGALRM`.
5. `process_files` returns the job, without the scenes. `satpy_cli` then calls `check_results`, which drains the `produced_files` queue (a plain `queue.Queue`), checks every URI (local file via `os.path.getsize`, `s3://` via `trollflow2.plugins.s3.check_s3_file`) and returns the nominal files and whether any were missing or empty.
6. `create_output_messages(job, nominal_files)` walks the product list with `plist_iter` and creates a `file` message for every format whose `filename` is nominal (the metadata `FilePublisher` used to publish: input metadata, `extra_metadata`, `uri`, `uid`, `product`, `area`, …; topic composed from `publish_topic`, or None so pytroll-runner uses its own), and a `dispatch` message for every `dispatch` item.

The plugins still support several areas in the internal structure, and most plugin tests use multi-area structures, read with `trollflow2.tests.utils.read_internal_config`.

### Worker (plugin) contract (`trollflow2/plugins/__init__.py`)

- Workers are either bare functions `fun(job, **kwargs)` **or** classes with `__call__(self, job)`. Class-based plugins that need constructor arguments must implement `__setstate__` because they are instantiated by YAML via `!!python/object:...`. If a plugin has a `stop()` method, `process_files` calls it during cleanup.
- Workers communicate exclusively via mutation of the `job` dict. Typical keys added along the way: `scene` (created by `create_scene`), `resampled_scenes` (by `resample`, keyed by area name). `create_scene` adds `start_time`, `end_time` and `sensor` of the scene to `input_mda`, and `load_composites` the `platform_name` of the loaded data, unless already given; plugins running before `load_composites` (`covers`, `check_sunlight_coverage`) need `platform_name` in the message or via `--mda`.
- **Ordering matters.** A reasonable default chain is `create_scene → load_composites → resample → save_datasets`; auxiliary filters (`covers`, `check_metadata`, `metadata_alias`, `sza_check`, `check_sunlight_coverage`, `check_valid_data_fraction`) are inserted where they can short-circuit the earliest, and `add_overviews` runs after `save_datasets`.
- Most plugin configuration is read from the product list through `_get_plugin_conf` / `get_config_value` in `dict_tools.py`, which does a **hierarchical lookup**: it walks up the dpath from the most specific level (product → area → product_list root → `/common/`; with a single area, the shared settings of the product list are at the product_list root) and returns the first hit. This is why the same option (e.g. `resampler`, `output_dir`, `fname_pattern`) can be set at any level and be overridden further down.
- `plist_iter(product_list, level=…)` is the standard iterator over the product list; `level='area'` yields once per area, `level='product'` once per (area, product), and the default yields once per (area, product, format). Each yield is `(flattened_config, local_config)` where `flattened_config` has inherited all parent-level keys.

### Save

- `save_datasets` collects delayed Satpy write results, optionally writes through `staging_zone`/`use_tmp_file` (via the `prepared_filename` context and the `renamed_files` post-rename context), computes them together with `satpy.writers.compute_writer_results`, and pushes the final filenames onto `job['produced_files']` (a `queue.Queue`). `call_on_done` callbacks (`callback_log`, `callback_move`, `callback_close`) can be wired for post-write actions; `early_moving: True` moves files as each writer finishes rather than after the whole scene.

### Logging

`trollflow2.logging.logging_on` configures logging from a dict config (default `DEFAULT_LOG_CONFIG`, from `satpy_cli -c`), keeping handlers already on the root logger (pytest's caplog). When run by pytroll-runner, everything `satpy_cli` writes to stdout/stderr is logged by pytroll-runner at DEBUG on its `pytroll-runner` logger.

### Signalling

- Send `SIGUSR1` to a running `satpy_cli` process to dump all thread tracebacks to stderr (`faulthandler`).

## Testing notes

- Tests live in `trollflow2/tests/`. `test_trollflow2.py` covers plugins, `test_launcher.py` covers reading the product list, job creation and the worker loop, `test_logging.py` covers the logging setup, `test_s3_plugins.py` covers the S3 helpers, `test_cli.py` covers the CLI, including an end-to-end run of `satpy_cli` in a subprocess with a message on stdin, as pytroll-runner runs it (pytroll-runner itself isn't used, as the released versions lack the features relied on).
- Ruff is configured to allow `assert` in tests (`per-file-ignores` in `pyproject.toml`).
- The test env pulls `pytroll-schedule`, `s3fs`, `netcdf4`, `bokeh`, `rasterio` in addition to the runtime deps — several plugins import these lazily and their tests will skip / error without them.
