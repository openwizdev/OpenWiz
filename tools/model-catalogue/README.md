# Model catalogue checker

Checks published provider model lists against `MODEL_CATALOGUE` in `crates/core/src/models/mod.rs`. When new models appear, it updates the built-in catalogue and display names and emits a JSON update summary for `.github/workflows/model-catalogue.yml` to push and open a pull request; when nothing changed, it does nothing.

## Run locally

```sh
python3 -I tools/model-catalogue/check.py --input path/to/models.json
```

## Run tests

```sh
python3 -I tools/model-catalogue/test_catalogue.py
```
