# cursor: Cursor CLI on the local driver

Login: agent's own login: `agent login` saves it locally (the macOS keychain, or ~/.config/cursor/auth.json on Linux), or the CURSOR_API_KEY the user set for the CLI; the driver never reads or passes it

Effort: none

Live check: #3555

The `cursor` harness row runs Cursor CLI (`agent`) as a builder through the user's own sign-in, under the [harness-row contract](../../harness-row.md). It is opt-in: no default changes, and the row runs only when a start names `cursor`. Everything here was read at **Cursor CLI 2026.11.22-e9042b2**, the version [`https://cursor.com/install`](https://cursor.com/install) serves, and from Cursor's CLI docs on 2026-11-28. Its `--help` text and runtime error formatting were read statically from that package's own JS bundle (`index.js`, `5255.index.js`, `7000.index.js`), never by running the CLI.

## Commands

| Turn | Command line |
| --- | --- |
| Start | `agent --print --output-format stream-json --trust --model <model> <mode's arguments> <prompt>` |
| Wake | `agent --print --output-format stream-json --trust --resume <session id> <mode's arguments> <prompt>` |
| Stop | the driver's own stop: it ends the turn's whole process tree |

- **Session id:** the first JSON line with a `session_id` key. In `stream-json` that is the `system`/`init` event, which the CLI prints once at the beginning of the session ([output format](https://cursor.com/docs/cli/reference/output-format#system-initialization)), so the id is known as soon as the run starts.
- **Wake keeps the recorded model:** wake passes `--resume <session id>` and omits `--model`. In Cursor CLI 2026.11.22-e9042b2 (`7000.index.js`), resuming without `--model` calls `setModelFromStoredId(gt.getMetadata("lastUsedModel"), s.configProvider)`, restoring the session's recorded model from its stored chat metadata.
- **`--trust`:** print mode refuses a workspace the user hasn't trusted with `Workspace Trust Required` and exit 1, unless `--trust`, `--yolo` or `-f` is passed. The driver's clone is a new folder each run, so both lines pass `--trust` ([parameters](https://cursor.com/docs/cli/reference/parameters#global-options): "Trust the workspace without prompting (headless mode only)").
- **Background process:** `agent` runs each shell tool command as its own detached process group under the turn (its bundled `shell-exec` module spawns each one with `detached: true`), and in print mode waits for background shells after its last message before it aborts them (the hidden `--background-shell-timeout` option's help). Stop ends them with the process tree; the fake simulates one such process.

## Model

`{model}` fills `--model <model>` as one whole argument on start ([parameters](https://cursor.com/docs/cli/reference/parameters#global-options)). Model ids use Cursor CLI's display model id form (`agent models` / `--list-models`, e.g. `sonnet-4`, `gpt-5`, or parameterized ids with bracket overrides such as `claude-opus-4-8[effort=high]`).

Cursor CLI 2026.11.22-e9042b2 does not silently fall back on an unknown model: `handleInitialModel` (`5255.index.js`) exits 1 before any turn with `Cannot use this model: <model>. Available models: <ids>`. Because the CLI refuses unknown models itself, no `precheck` is needed. The fake refuses an empty or blank `--model` with exit 2.

## Modes

| Mode | Arguments | What it does |
| --- | --- | --- |
| `force` | `--force` | "Force allow commands unless explicitly denied": every action runs except what `permissions.deny` and team policies block ([headless](https://cursor.com/docs/cli/headless#file-modification-in-scripts)) |

No `allowlist` mode is offered: Cursor CLI 2026.11.22-e9042b2 has no flag to enforce `allowlist` over an effective `approvalMode: "unrestricted"` from user or merged project config, so omitting `--force` can still run every action in print mode ([headless](https://cursor.com/docs/cli/headless#file-modification-in-scripts), [configuration](https://cursor.com/docs/cli/reference/configuration#optional-fields)). Requiring explicit approval of `force` prevents an owner from approving `allowlist` and getting Run Everything silently.

## The census check: do `-p` and `--resume` work together?

**Yes.** `--print` and `--resume [chatId]` are both global options that "can be used with any command" ([parameters](https://cursor.com/docs/cli/reference/parameters#global-options)), and the CLI's source agrees: its one agent action reads `--resume <chatId>`, restores `lastUsedModel` when `--model` is omitted, and starts the same `resume` session in print mode as interactively. Print mode refuses a resume only when that chat is running inside an `agent persist` session ("Chat … may still be running"), and this row never uses `agent persist`. A bare `--resume` with no id opens an interactive picker, so the wake line always passes the saved id. `--output-format json` is not used: it prints `session_id` only in the one object at the end of a successful run ([output format](https://cursor.com/docs/cli/reference/output-format#json-format)), so a wake during a long first turn would find no session id.

## Effort

The row's effort is `none`. Cursor CLI 2026.11.22-e9042b2 has no effort flag and no effort environment setting: its options list none ([parameters](https://cursor.com/docs/cli/reference/parameters#global-options)), and its own `--model` help says "Parameterized models accept quoted bracket overrides, e.g. 'claude-opus-4-8[context=1m,effort=high,fast=false]'". Effort is part of some model ids, never a separate argument, so a fixed argument can't add it and a start with an effort is refused with the driver's fixed refusal before anything starts.

## Usage limits

`row.json`'s `limit` pattern is `^(?:ConnectError:\s*\[resource_exhausted\]|(?:Error:\s*)?(?:You(?:'ve| have) hit your usage limit|Rate limit exceeded|Usage limit exceeded)\b)`. In Cursor CLI 2026.11.22-e9042b2, HTTP 429 maps to ConnectRPC `ResourceExhausted` (`index.js`), and print mode catches errors and writes `String(error)` to stderr with exit 1 (`7000.index.js`), producing `ConnectError: [resource_exhausted] <detail>` or Cursor's structured usage/rate-limit text (`FREE_USER_USAGE_LIMIT`, `PRO_USER_USAGE_LIMIT`, `RATE_LIMITED`, `GENERIC_RATE_LIMIT_EXCEEDED`, `USAGE_LIMIT_EXCEEDED`). The pattern is anchored at line start so `stream-json` assistant messages quoting it do not false-positive. The line carries no reset time, so the driver waits its fixed 60 seconds and resumes once on the same session and recorded model.

## Signed out

In print mode, Cursor CLI 2026.11.22-e9042b2 exits 1 with `Error: Authentication required. Please run 'agent login' first, or set CURSOR_API_KEY environment variable.` or `Authentication required. Please run 'agent login' to authenticate.` (`7000.index.js`), and Cursor's authentication troubleshooting docs also document `Not authenticated` ([authentication](https://cursor.com/docs/cli/reference/authentication#troubleshooting)). `row.json` anchors both patterns at line start so a `stream-json` assistant message quoting them still starts. `login_command` is `agent login` and `login_env` is `CURSOR_API_KEY` (name only; the driver never reads or passes it).

## Against boat.dev

Checked against `boat 1.0.105` (`adapters/boat/fixtures/prompt-help-1.0.105.txt`) and boat.dev's docs and live catalog on 2026-11-28 ([harnesses-and-models](https://docs.boat.dev/integrated-agents/harnesses-and-models.md), [provider-models](https://boat.dev/api/provider-models), [tools](https://docs.boat.dev/machines/tools.md)):

| boat.dev offers | This row |
| --- | --- |
| `boat prompt --provider` for Cursor | **None.** `boat 1.0.105` lists `--provider` values `codex`, `claude`, `pi`, `opencode`, `prime`, `kimi`, `mistral` (and the 2026-11-28 catalog adds `antigravity`). boat.dev only pre-installs `agent` / `cursor-agent` on the sandbox image with no `--provider` wrapper, model list, or thinking levels. |
| Models and thinking levels | None offered by boat.dev for Cursor. This row passes `{model}` unchanged to `agent --model`, keeps the recorded model on `--resume`, declares `effort: none` (Cursor puts effort only inside parameterized model ids), surfaces `agent login` / `CURSOR_API_KEY` on sign-in failure, and waits out AD2 usage limits before resuming once. |

## The fake

`fake` parses the documented global options in any order, as `--name value` or `--name=value`, and exits 2 on anything else: an unknown option, `--api-key`, `--model` on `--resume`, an empty or blank `--model`, a missing value, a value outside `--output-format`, `--mode` or `--sandbox`'s choices, a `-H` or `--header` value without a non-empty `Name: Value` header, `--stream-partial-output` without `stream-json`, `--resume` with `--continue`, or a bare `--resume` in print mode. It simulates only the start and wake above, exits 3 on any other documented command line (a subcommand, or a run other than print mode with `stream-json`), exits 1 without `--trust`, `--force` or `--yolo`, prints each signed-out line on `FAKE_CLI_SIGNED_OUT`, and prints `ConnectError: [resource_exhausted] Resource exhausted` with exit 1 on `FAKE_CLI_LIMIT=now` or `first`. `test_row.py` checks all of these, including signed-out false positives, effort refusal, and AD2 wait-and-resume end to end.

Synthetic: `fake` is the only CLI here.
