# trollflow2

Trollflow2 runs a [Satpy](https://github.com/pytroll/satpy) product generation chain, configured in a product list,
on a set of satellite data files:

```
satpy_cli -p examples/pl.yaml -c log_config.yaml <files>
```

To process the data of incoming Posttroll messages and to publish the produced files, run `satpy_cli` with
[pytroll-runner](https://github.com/pytroll/pytroll-runner), see `examples/runner.yaml`.

Trollflow2 supports Python 3.12 and newer in Linux. Other systems might work, but the tests are not run on them.
