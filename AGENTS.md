# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Common commands

Run the tests (from the repo root):

```
pytest trollflow2/tests
```

Single file / single test:

```
pytest trollflow2/tests/test_config.py
pytest trollflow2/tests/test_saving.py::test_save_datasets
```

Lint (ruff is configured in `pyproject.toml`; line length 120; pre-commit also runs isort):

```
ruff check .
```

Pre-commit hooks (ruff + trailing-whitespace + end-of-file-fixer + isort) run via `pre-commit run --all-files`.

The CI environment is a conda env built from `continuous_integration/environment.yaml`; install for editable dev with `pip install --no-deps -e .` after the conda env is active. Python 3.12+ is required (declared in `pyproject.toml`), CI tests 3.12/3.13/3.14.

## Entry point

One console script: `satpy_cli` → `trollflow2.cli:main`. `satpy_cli -p <product list> [-c <log config>] <files…>` validates the product list (exit 2 if invalid), runs the workers on the files once, checks the produced files, prints `Written output file : <path>` (`WRITTEN_FILE_PREFIX`) for every nominal file, and exits 1 if processing raised or a file is missing or empty (0 when a worker stopped the processing with `AbortProcessing`).

There is no daemon. pytroll-runner 0.3.x (unchanged) subscribes to messages, runs `satpy_cli` per `file`/`dataset` message with the message's files appended, and publishes the printed files via `output_files_log_regex` (see `examples/runner.yaml`). Nothing of the message except the files reaches `satpy_cli`; all metadata come from the data.

## Architecture

- `config.py` reads the product list with `ProductListLoader` (an `UnsafeLoader` subclass, for `!!python/name:` workers, with the anchored `!tuple` resolver registered on it only), copies the tree node by node (`_copy_tree`, so YAML aliases never share objects — `copy.deepcopy` would keep them shared), validates it, and builds `ProductList(area, settings, products, workers)` of `Product(name, settings, formats)` and `Format(settings, filename, staged_filename)`. Every product gets its own `Format` objects (from its `formats`, the root `formats`, or `DEFAULT_FORMATS`).
- `ProductList.get(key, product=None, fmt=None, default=None)` is the hierarchical lookup: format → product → root. Plain dict access; pass the default as `default=` (a positional default raises `TypeError`).
- `schema.py` declares the settings: `CORE_SETTINGS` and, for each worker, the `settings` given with the `@worker(settings=…, after=…, check=…)` decorator. `validate` reports every problem at once in a `ProductListError`: unknown keys (with `REMOVED_SETTINGS` hints and close-match suggestions), wrong level or type, settings of workers not in the chain, worker kwargs not matching the signature, workers before their `after` workers, and the workers' own `check` functions (run only if everything else is valid). Nothing is ever forwarded implicitly: reader, load, resample and writer options go through `reader_kwargs`, `scene_load_kwargs`, `resample_kwargs` and `writer_kwargs`.
- `job.py`: `Job` dataclass (`input_files`, `product_list`, `products` — the working set filters prune with `remove_product`, `mda`, `scene`, `resampled_scene`, `produced_files`). `run_workers` calls `fun(job, **kwargs)` in order, stops on `AbortProcessing` or when no products are left.
- `plugins/core.py`: `create_scene` (adds `start_time`, `end_time`, `sensor` to `mda`), `load_composites` (by resolution, adds `platform_name`), `aggregate`, `resample` (named area; `area: null` with coarsest/finest area, native resampler, or as-is). `plugins/saving.py`: `save_datasets` composes file names with trollsift from `mda` + `area`/`areaname`/`product`/`productname`/`format`, skips products missing from the scene (explicit membership check), computes everything once, handles `staging_zone`/`use_tmp_file` (names reserved with `mkstemp`, staged files removed on failure); remote (`s3://`) outputs stay in the staging zone with `Format.staged_filename` for `plugins/s3.py:uploader`. `plugins/filters.py`: `check_metadata`, `metadata_alias`, `covers`, `check_sunlight_coverage`, `check_valid_data_fraction`; those needing `platform_name` must be after `load_composites` (enforced).
- `results.py`: `check_results` checks every file (local or S3) and returns `(nominal, failed)`.
- `logging.py`: `setup_logging` with `dictConfig`, keeping the handlers already on the root logger (pytest's caplog).

The audit of the previous implementation is in `specs/` (untracked); the rewrite avoids its findings.

## Testing notes

- Tests live in `trollflow2/tests/`, one file per module. `conftest.py` has a small lon/lat `area_def`, a two-dataset `scene` and a `cf_file` for the `satpy_cf_nc` reader; `utils.make_product_list` builds product lists from YAML snippets.
- `test_cli.py` has a full chain run on a CF file and an end-to-end run through `pytroll_runner.run_and_publish` with `posttroll.testing.patched_publisher`, spawning `python -m trollflow2.cli`.
- Ruff is configured to allow `assert` in tests (`per-file-ignores` in `pyproject.toml`).
- The test env needs `pytroll-schedule`, `s3fs`, `netcdf4`, `rasterio`, `pytroll-runner` and `posttroll` in addition to the runtime deps.
