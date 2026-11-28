# Release fixture isolation

The release proof job failed when one test copied another test's temporary
CLI override while its directory was being removed. The focused regression
requires the override to reach only the fixture that requested it.

```text
python3 tools/release/test.py ReleaseRunner.test_patched_cli_overrides_cached_template_tools
FAIL: test_patched_cli_overrides_cached_template_tools
    self.assertTrue((patched.cli.parent / "override-marker.txt").is_file())
AssertionError: False is not true
FAILED (failures=1)
```
