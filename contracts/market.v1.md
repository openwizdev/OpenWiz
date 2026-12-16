# Market Search Contract v1 (`openwiz.market.v1`)

Status: shipped in OpenWiz 0.1.4.

`openwiz market search <need> [--json]` searches the public OpenWiz market
index for tools, skills and drivers that match `<need>`.

## Command form

```text
openwiz market search <need> [--json]
openwiz market search --help | -h
```

- `<need>` is one required non-blank UTF-8 argument (no NUL or ASCII control
  characters).
- `--json` selects the `openwiz.market.v1` JSON report. Duplicate `--json`,
  unknown options, extra operands or non-UTF-8 arguments exit `2` without
  contacting the index or running local probes.
- `--help` or `-h` prints human help (wrapped in `openwiz.cli-help.v1` when
  `--json` is also present) and exits `0` without contacting the index.

## Index read and privacy boundary

- One read per search, from the fixed HTTPS URL
  `https://openwiz.dev/market/registry.json`, using `/usr/bin/curl` with fixed
  arguments (`--disable`, `--silent`, `--show-error`, `--fail`, `--max-time 60`,
  `--proto =https`, `--max-redirs 0`, `--no-progress-meter`), a cleared
  environment and closed stdin.
- The read is capped at 60 seconds and is not retried.
- No credentials, cookies, tokens, environment variables or local files are
  sent or read during the index fetch.
- Duplicate JSON keys, duplicate listing ids, unknown status values or missing
  required listing fields fail closed as `state: "unknown"`, never as zero
  results.

## Ranking and installability

- Query tokens (case-insensitive words from `<need>`) must all match across a
  listing's `id`, `name`, `summary`, `tags`, `plugs_into`, `publisher`,
  `category` or `command`.
- Every matching `verified` listing ranks strictly before every matching
  `listed` listing, regardless of lexical score. Within each tier, hits sort by
  relevance score descending and `id` ascending.
- Only a `verified` listing with `stage == "available"` and a `proof` or
  `package` record can report `installable: true`.
- A `listed` listing is always `installable: false` and is never presented as
  installable in text or JSON output.

## Local fit probes

For each matched hit, `market search` reports read-only local fit:

- `command` and `on_path`: checks whether the hit's command basename (explicit
  `command`, else `package.driver`, else `id` for `tool`, `harness`, `driver`
  or `mcp-server` listings; `null` / `not_applicable` for pure skills without a
  command) exists as an executable file on `PATH` using metadata checks only.
- `github_backed` and `github_signed_in`: for GitHub-backed hits (`github.com`
  URL/proof/key host, `package.repository`, or `github` tag/plug), runs at most
  one read-only `gh auth status` probe per search with closed stdin and
  discarded stdout/stderr (no token output, no `GH_TOKEN`/`GITHUB_TOKEN`
  forwarded). Non-GitHub hits report `github_signed_in: "not_applicable"`.
- Neither probe asks for or opens a password, token or key file.

## Outcomes and exit codes

- `state: "complete"` (exit `0`): the index was read and parsed; `reason` is
  `null` and `hits` is the ordered array (possibly empty when nothing matched).
- `state: "unknown"` (exit `1`): the index read timed out after 60 seconds,
  failed, or returned malformed/duplicate data. `reason` is a non-empty string
  and `hits` is `null`. A timeout or read failure never reports zero results.
- Exit `2`: usage error; stdout is empty in text mode or `openwiz.cli-error.v1`
  with `--json`.
- Exit `1` with no JSON report: stdout write/flush failed.
