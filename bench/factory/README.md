# Factory bench runner

`bench/factory/run.py` prepares disposable benchmark tickets and scores merged results under [`contracts/factory-bench.v1.md`](../../contracts/factory-bench.v1.md). It uses only the Python standard library and the owner's signed-in `gh`.

## Prepare disposable tickets

Preview the number of disposable repositories and the cap-based cost estimate without creating anything:

```sh
python3 -I bench/factory/run.py prepare <version> --owner <account>
```

Create one private disposable repository (`openwiz-bench-<version>-<id>`) and one ticket per task after confirming the estimate:

```sh
python3 -I bench/factory/run.py prepare <version> --owner <account> --yes
```

`prepare` starts no agents; the fleet runs on those tickets through `launch-fleet` as usual.

## Score merged results and clean up

Judge each task's merged pull request with its timeout, write `bench/factory/results/<version>.json`, and clean up scored disposable repositories (archive them if deletion is refused):

```sh
python3 -I bench/factory/run.py score <version> --owner <account>
```

Any task with no merged pull request within its wall-clock cap is recorded as `unproved: not merged`. If a GitHub read or clone fails, the result records `unproved: read failed` or `unproved: clone failed` and the runner keeps that repository.

## Offline tests

Run the fixture suite with no real network, tokens, or GitHub account:

```sh
python3 -I bench/factory/test_run.py -v
```
