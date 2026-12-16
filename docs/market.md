# Market search

`openwiz market search <need> [--json]` searches the public OpenWiz market
index at `https://openwiz.dev/market/registry.json` for tools, skills and
drivers that fit a need.

## Usage

```text
openwiz market search review
openwiz market search review --json
```

## Behaviour

- **One read, no credentials:** reads `https://openwiz.dev/market/registry.json`
  once per run over HTTPS (`--proto =https`, capped at 60 seconds, no
  redirects, cleared environment). It sends no credentials and opens no
  password, token or key file.
- **Verified first:** matching `verified` listings always rank ahead of
  matching `listed` listings.
- **Listed is never installable:** a `listed` item always reports
  `installable: false` in JSON and `(not installable)` in text output.
- **Local fit:** for each hit, checks whether its authoritative executable
  (e.g. `gemini` for `gemini-cli`, `boat` for `boat-dev`) is on `PATH` via
  metadata checks and, for GitHub-backed listings (including GitHub proof URLs),
  checks `gh auth status` once as a read-only probe with no token output only
  when no plaintext `gh` `hosts.yml` credential file is present on disk
  (otherwise reporting `github_signed_in: "unknown"` rather than opening it).
- **Timeouts are unknown:** if the 60-second read times out (or the index is
  unreadable or invalid), `market search` reports `state: "unknown"` with a
  reason and `hits: null` (exit `1`), never zero results.

See [`contracts/market.v1.md`](../contracts/market.v1.md) and
[`contracts/market.v1.schema.json`](../contracts/market.v1.schema.json) for the
full schema and exit codes.
