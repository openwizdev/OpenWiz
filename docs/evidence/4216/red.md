# V1 red run

Claim: the approved path contains the Docker API-check record.
Plausible bug: the record exists only as a comment, leaving the downstream builder without the merged copy to compare. The existing API-check form does not verify individual record paths.

The documentation presence check, run before creating the record:

```sh no-run: needs the OpenWiz checkout and its driver evidence files
if test -s docs/drivers/api-checks/docker.md; then
  printf '%s\n' 'PASS: Docker API-check record exists'
else
  printf '%s\n' 'FAIL: Docker API-check record is absent'
  exit 1
fi
```

```text
FAIL: Docker API-check record is absent
Exit 1
```
