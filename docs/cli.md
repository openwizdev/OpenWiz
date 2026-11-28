# Using OpenWiz from a terminal

OpenWiz's command line is for agents, scripts and people alike: explicit commands, each with `--json`. It is a thin client: nothing here adds a CloudRoom operation or a safety limit. People who want a visual view use [the app](https://openwiz.dev/app).

## Explicit commands

- `openwiz help --agent` prints one compact JSON catalogue of every shipped command, flag, effect, result schema and exit code ([`contracts/cli.v1.md`](../contracts/cli.v1.md)). It reads no source and writes no state.
- Every command but `help --agent` (always JSON) and `github token` (the token alone) takes `--json` and then prints exactly one document on stdout, its existing report or an `openwiz.cli-error.v1` error. Exit codes are fixed per command in the catalogue.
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

## `openwiz settings set`

From the home checkout, run
`openwiz settings set <path> <value> --by <settings tab|Wiz chat> [--json]`
on the owner's request. Pass the source as one argument, for example
`openwiz settings set telemetry false --by 'Wiz chat' --json`.
The value is one argument and keeps its JSON type when it is valid JSON.
Use the same member path escaping as `show`.

The command validates the whole proposed file against the stored settings
contract. It checks new or changed model picks and accounts against the saved
offered-models snapshot, and new or changed driver entries against the installed
drivers. It refuses an invalid change with exit 5 and leaves the file byte for
byte unchanged. A successful save reports the old and new value and keeps the
ten most recent earlier versions. In a Git home repository, each saved write
also makes one local commit of `.openwiz/settings.json` alone on the
`openwiz/settings` branch (through a separate worktree, without pushing or
touching the default branch or checkout) with message
`settings v<N>: <paths>`. See the
[settings command contract](../contracts/settings-cli.v1.md) for exit codes and
JSON answers.

## `openwiz settings restore`

From the home checkout, run `openwiz settings restore [--force] [--json]`
to rebuild `.openwiz/settings.json` from the tip of the local
`openwiz/settings` branch. Without `--force`, it refuses with exit 5 if
`.openwiz/settings.json` already exists and leaves the file unchanged. It exits
3 when no `openwiz/settings` backup exists, 1 on an unreadable or invalid
backup, and 2 for invalid arguments. See the
[settings command contract](../contracts/settings-cli.v1.md) for JSON answers.
