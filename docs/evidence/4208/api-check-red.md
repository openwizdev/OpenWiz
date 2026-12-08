# V1 record-presence proof

V1 requires the vendor record at the path the driver ticket reads. A comment alone can leave that path empty. The presence check below detects the missing file. Source review and comment comparison cover its contents.

Run from the repository root.

```sh no-run: needs the OpenWiz checkout and its driver evidence files
record=docs/drivers/api-checks/claude-code-cloud.md
if ! test -s "$record"; then
  printf '%s\n' "FAIL V1: $record is missing or empty."
  exit 1
fi
printf '%s\n' "PASS V1: $record exists and is nonempty."
```

Before the record was added, the command exited 1.

```text
FAIL V1: docs/drivers/api-checks/claude-code-cloud.md is missing or empty.
```
