# Using OpenWiz from a terminal

OpenWiz's command line is for agents, scripts and people alike: explicit commands, each with `--json`. It is a thin client: nothing here adds a CloudRoom operation or a safety limit. People who want a visual view use [the app](https://openwiz.dev/app).

## Explicit commands

- `openwiz help --agent` prints one compact JSON catalogue of every shipped command, flag, effect, result schema and exit code ([`contracts/cli.v1.md`](../contracts/cli.v1.md)). It reads no source and writes no state.
- Every command takes `--json` and then prints exactly one document on stdout, its existing report or an `openwiz.cli-error.v1` error. Exit codes are fixed per command in the catalogue.
- Explicit commands never prompt or wait for a terminal.
- `openwiz` with no arguments prints the help (`openwiz --help`) in a terminal. Piped, it is a usage error (exit 2), as is `openwiz ui`.

## Experimental

`tools/memo` is not an `openwiz` command and is not in `help --agent`. Any harness can run `python3 -I tools/memo/memo.py`. See [MeMo](memo.md).

## `openwiz settings show`

From the home checkout, run `openwiz settings show [<path>] [--json]`
to read `.openwiz/settings.json`. A path selects one value, for example
`roles.reviewer.model`. Escape a literal dot with `\.` and a literal
backslash with `\\`. Each key's `last_used_at` comes from the home
key-use log and reads `never` when no use is recorded.

The command exits 3 with a missing-file answer when no settings file
exists, 1 on a failed read or invalid file, and 2 for invalid arguments
or a path that selects no value. See the
[settings command contract](../contracts/settings-cli.v1.md) for JSON answers.
