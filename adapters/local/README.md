# The local driver

Login: stays on your machine
Effort: passed as each harness's own flag, as the table below says, on the start's turn and every wake's; any other harness or level is refused with driver v1's refusal text before anything is saved, cloned or started, and a start without an effort runs at the harness's default.

| Harness | Effort (`claude`'s levels as its `--help` lists them, `codex`'s as its configuration reference does, since `codex exec --help` lists none; both recorded in `fixtures/help/`) |
| --- | --- |
| `claude` | `--effort <level>`, for low, medium, high, xhigh and max, with `CLAUDE_CODE_EFFORT_LEVEL` set to the same level (it outranks the flag) |
| `codex` | `codex exec -c model_reasoning_effort=<level>`, for low, medium, high, xhigh, max and ultra |
| `agy` | `--effort <level>`, for low, medium, high, xhigh and max, at start and at each wake ([its row](harnesses/agy/README.md)) |
| `amp` | `--effort <level>`, for none, minimal, low, medium, high, xhigh and max, with the model from `--model`, at start only ([its row](harnesses/amp/README.md)) |
| `auggie` | can't: its row's effort is none ([why](harnesses/auggie/README.md)) |
| `copilot` | can't: its row's effort is none ([why](harnesses/copilot/README.md)) |
| `gemini` | can't: its row's effort is none ([why](harnesses/gemini/README.md)) |
| `goose` | can't: its row's effort is none ([why](harnesses/goose/README.md)) |
| `junie` | can't: its row's effort is none ([why](harnesses/junie/README.md)) |
| `kilo` | can't: its row's effort is none ([why](harnesses/kilo/README.md)) |
| `kimi` | can't: its row's effort is none ([why](harnesses/kimi/README.md)) |
| `oz` | can't: its row's effort is none ([why](harnesses/oz/README.md)) |
| `pi` | can't: its row's effort is none ([why](harnesses/pi/README.md)) |
| `qwen` | can't: its row's effort is none ([why](harnesses/qwen/README.md)) |
| a row not listed above | its row's `effort` form ([harness-row.md](harness-row.md), section 4), as its README's `Effort:` line says; until its line is added here, the kit run against this driver can't read its effort and fails `start` |
| any other harness | can't (the driver runs no other harness) |

Both CLIs say the levels a model takes depend on the model, and Claude Code runs a level a model doesn't support at the highest one below it; the driver passes exactly the level it was sent and can't see a model's own list. `ultracode` is not passed: `claude --help` doesn't list it, and Claude Code documents it as a mode that runs at `xhigh`, not an effort level.

The default host: a [driver v1](../../kernel/driver.v1.md) that runs builders on the machine it runs on, your computer or a VPS, with the harnesses you have already signed into. One Python file, standard library only. **Platforms:** Linux and macOS, Python 3.9 or later (it finds a run's processes through `/proc` on Linux, and through each turn's process group, `ps`'s process table and `lsof`'s list of processes writing to the run's log on macOS, never another process's environment). On macOS, a process that leaves its turn's group, closes or redirects its output (as a daemon does), and is orphaned before the supervisor's next look is out of reach of `stop`. If `lsof` can't run there, or fails other than by finding nothing, macOS uses only the turn groups and the processes the supervisors recorded: a detached worker they never recorded can survive `stop`, even while it holds the log open, and `stop` says on stderr that it could not check the run's output file.

```sh
echo '{"repository":"example/site","ticket":7,"skill":"build-ticket","harness":"claude","model":"claude-opus-5-5"}' \
  | adapters/local/driver start             # {"run": "run-0123456789ab"}
echo '{"run":"run-0123456789ab"}' | adapters/local/driver wake
echo '{"run":"run-0123456789ab"}' | adapters/local/driver stop
adapters/local/driver version               # {"driver": "local", ..., "can": [..., "many-at-once", "effort"]}
```

- **Harnesses:** `claude` runs `claude -p <prompt> --model <model> --permission-mode <mode>`; `codex` runs `codex exec --model <model> --sandbox <mode> <prompt>`. A start with an effort adds that harness's effort option, as the Effort table says. Each is found on `PATH` when the run starts. A harness that isn't installed, or isn't one of these, is a JSON error whose `next` says what to do.
- **Harness rows:** any other harness is a row, `harnesses/<harness>/row.json`, under the [harness-row contract](harness-row.md): its program, its start and wake command lines, how it knows its session id, its permission modes, its effort and where its login lives. `start` reads the row only for the harness it names; a missing or broken row is a JSON error that names the row file and starts nothing, and the "use one of" error lists the built-ins plus the row folders. A row's turns get its `env` and only the approved mode's arguments; stop (after the row's own `stop` command, when it has one), the approvals, the first-turn watch and the credential check are the same as for the built-ins. A start with an effort its row can't take is refused and starts nothing, never falling back to a default. Each row adds one folder and touches no shared file.
- **Permission mode:** the owner chooses it once, during setup, for each repository and harness, and saves it in two places. On this machine, outside any repository, it goes in `$OPENWIZ_LOCAL_STATE/approvals.json` (owner-only, mode 600), as `{"<owner>/<name>": {"claude": "<mode>"}}`. In the repository's `docs/agents/fleet.md`, it goes in one row: `| Harness permission mode | `<mode>` |`, or, since Claude Code and Codex take different values, in one row per harness: `| Harness permission mode (claude) | `<mode>` |` and `| Harness permission mode (codex) | `<mode>` |`. Use a `claude --permission-mode` value for claude and a `codex --sandbox` value for codex. `start` checks this machine's approval for the harness it starts before cloning, and the clone's row for that harness (its own row, or else the single row) must match it exactly. A file with both the single row and that harness's own row is refused; once a file has any per-harness row and no single row, a harness without its own row is refused, and both errors name the harness. Once a file has a per-harness row, every row's first cell is read with its spaces trimmed and collapsed, as Markdown tables allow, so an aligned copy of a row still counts as that row. Only the approved value is passed, unchanged, as that harness's own option. The driver never uses a mode it read only from a repository, and never chooses, adds or widens one. With no approval on this machine, an approvals file others can change, or a missing or different row, `start` refuses before anything runs, and its `next` names the setup step that fixes it. Without a mode, a stock harness in `-p`/`exec` refuses every tool and the builder can do nothing.
- **No credential in a start field:** `start` refuses a field whose value has a credential's shape, by the driver kit's own check (`kernel/driver-kit/kit.py`), before it saves or runs anything, and its error names the field, never the value.
- **Logins:** none. The driver adds no login or token. Each turn, and the clone, inherit the environment of whoever runs the driver (the turn also gets `OPENWIZ_RUN`). A row's harness also gets the row's fixed `env` and the requested effort's setting, which pass the kit's credential check; the turn's supervisor keeps the driver's environment unchanged. The harness's and `gh`'s own sign-ins decide what they may reach.
- **Workspaces:** each run gets its own fresh clone of the request's repository (`gh repo clone`, the person's own signed-in GitHub CLI), in `$OPENWIZ_LOCAL_STATE/work/<run>`. Every turn of that run works there, and two runs never share a checkout. A workspace stays after `stop`, in case it holds unpushed work; delete it when you are done.
- **First turn:** `start` watches the first turn for `$OPENWIZ_LOCAL_SETTLE` seconds (default 30) before it answers. A first turn that has already ended with a non-zero exit, or with a log line that opens, after at most two short labels such as `Error:`, with a refusal or sign-in diagnostic (such as a denied tool permission, an expired login, or a bare `Unauthorized` status: a harness refusing its tools can still exit 0), fails `start`; a clean turn's summary that only mentions permissions, logins or unauthorized requests does not. A first turn that ended cleanly, exit 0, simply finished, and `start` answers its run.
- **Errors never repeat raw output:** the clone's and every turn's output goes only to the run's owner-only log (`$OPENWIZ_LOCAL_STATE/<run>.log`). A failed clone or first turn answers a fixed reason (not signed in, refused a tool, failed, could not clone), its exit code, and that log's path.
- **Runs:** `start` saves the run, then runs its first turn. A run whose first turn began but couldn't be saved is ended, and its error says the outcome is unknown and what to check; it never says retry. `wake` runs another turn on the same ticket, in which the agent edits its own status note. While the run's last turn is still running, `wake` answers `woke: true` and starts no second turn, so one ticket never has two agents. On Linux, `stop` ends every process the run's turns started, whatever their session or environment: a polite signal, then a kill after 10 seconds. Each turn runs under a small supervisor (`driver --turn`) that keeps every process it starts (a Linux subreaper), so a worker in its own session or with a clean environment is still stopped. On macOS, `stop` ends every process it can find, within the gap and the `lsof` fallback above. A wake and a stop on one run take turns under its lock. Several runs at once are independent.
- **State:** each run's request, its workspace and each turn's output log, owner-only, in `$OPENWIZ_LOCAL_STATE` (default `~/.local/state/openwiz-local`).
- **Usage limits and overload:** when a turn ends non-zero with a usage-limit or overload message in the last lines of its log (built in for `claude` and `codex`, or via a row's optional `limit` pattern), its supervisor waits out the window (`reset + 15 s + up to 30 s` random jitter, or `60 s` then `120 s` then stop for overload with no reset time) and resumes once with the normal wake prompt on the same harness and model. Resets more than 6 hours away are not waited for; during a wait (or before a >6-hour reset), `wake` refuses under D3 naming the limit and reset time, and `start`'s first-turn check reports a limit the same way.
- **On a VPS:** sign in to the harness and to `gh` there, and run the driver there, for example over `ssh`.
- **Linux process environment:** on Linux, each turn gets an owner-only shell helper (`BASH_ENV`, plus `CLAUDE_ENV_FILE` for `claude`, sourcing any existing file) that raises the shell's `/proc/self/oom_score_adj` to 500 while the harness keeps its default; when the driver's cgroup sets a CPU quota (`cpu.max` or `cpu.cfs_quota_us`/`cpu.cfs_period_us`), the turn also gets `OMP_NUM_THREADS`, `PYTHON_CPU_COUNT` and `CARGO_BUILD_JOBS` set to the ceiling of quota over period unless already set. Nothing changes on macOS or when no quota is set.

`schema.json` is byte for byte the kit's `kernel/driver-kit/schema.json`.

## Usage

`adapters/local/driver usage` implements [driver v1's optional `usage` command](../../kernel/driver.v1.md#optional-usage) and answers in [usage v1](../../contracts/usage.v1.md) (`openwiz.usage.v1`). It validates the `{"accounts": [...]}` JSON object on stdin, refuses unknown fields, duplicate keys, duplicate lanes, or credential-shaped values without running any harness, writes nothing to `$OPENWIZ_LOCAL_STATE`, and starts no agent turn beyond the `/usage` read.

- **Claude Code (`claude -p '/usage'`):** written against Claude Code 2.1.337 (matching the 2.1.332+ `/usage` layout). For each `claude` account, runs `claude -p '/usage'` in an isolated temporary directory with that account's `CLAUDE_CONFIG_DIR` when `profile` supplies one, parses the `Session`, `Weekly` (`all models`), and per-model weekly (`Weekly (<Model>)`) windows and reset times (UTC `YYYY-MM-DDTHH:MM:SSZ` or `null`), and emits only those public numbers. A signed-out account reports `status: "signed-out"` with `windows: []` and no `message` field. Ambiguous config folders, non-`CLAUDE_CONFIG_DIR` profile variables, missing binaries, timeouts (with process-group cleanup and a total budget across accounts), oversized output, non-zero exits, or unparseable output fail closed as `unavailable` (`reason: "probe-failed"`, `message: "probe failed"`), never zero. Raw `claude` output and identifiers never appear in stdout or stderr.
- **Codex (`codex app-server`):** written against Codex CLI 0.174.0's app-server protocol (`codex app-server generate-json-schema`). For each `codex` account, picks its Codex home (the profile's `CODEX_HOME` folder under `~`, else the inherited `CODEX_HOME`, else `~/.codex`), then starts `codex app-server` over stdio in an isolated temporary directory with `CODEX_HOME` set to a disposable home that links only that home's `auth.json`, so Codex's startup writes (state databases, `installation_id`, plugin cache) never touch the account's home while Codex keeps its own sign-in. It sends only `initialize`, `initialized` and `account/rateLimits/read`, then closes it and ends its process group. It never sends `account/rateLimitResetCredit/consume` or any other write. The `rateLimits` snapshot's `primary` and `secondary` windows become `5h` (300 minutes) and `Weekly` (10080 minutes) with `usedPercent` and `resetsAt` (UTC, or `null`). The answer's account id, reset-credit details and notifications are never kept. `codex account authentication required` reports `status: "signed-out"` with `windows: []` and no `message`. A missing binary, a timeout (inside the shared total budget), malformed or oversized output, any other error (an API-key login has no meter), a profile variable other than `CODEX_HOME`, two accounts sharing one Codex home, a keyring sign-in store (`cli_auth_credentials_store` other than `file`) with no `auth.json`, no window, an unknown or non-integer window length, or a percentage outside 0 to 100 fails closed as `unavailable` (`reason: "probe-failed"`), never zero.
- **Other harnesses:** every harness row other than `claude` and `codex` reports `unavailable` (`reason: "no-meter"`, `message: "this harness has no meter command"`) without starting any process.

```sh
python3 -I adapters/local/test_usage.py
python3 -I adapters/local/test_usage_codex.py
PATH="$PWD/adapters/local/fixtures/usage:$PATH" python3 -I kernel/driver-kit/usage_check.py --driver adapters/local/driver
```

## Tests

```sh
python3 -I adapters/local/test_driver.py    # the kit's five checks and every rule above, with a synthetic claude, codex and gh
python3 -I adapters/local/test_harnesses.py # the kit check for harness rows: its planted rows, then every row in harnesses/
```

The real-host run is the kit's, on a throwaway ticket, with a real signed-in harness and `gh`. The throwaway repository's `docs/agents/fleet.md` needs its `Record authors` row and its `Harness permission mode` row, and this machine's `approvals.json` the same mode for that repository and harness:

```sh
python3 -I kernel/driver-kit/kit.py --driver adapters/local/driver --repo <owner>/<throwaway> --ticket <n> \
  --harness claude --model <model>
```
