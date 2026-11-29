# Daytona API check

The [API check](../api-check.md) for the Daytona driver ticket,
[#3481](https://github.com/openwizdev/OpenWiz/issues/3481), under
[driver v1](../../../kernel/driver.v1.md). It reads Daytona's public v2 CLI and
API documentation only. Nothing was signed in, no key was used and no sandbox
was started. The record below is also posted once on #3481.

One sandbox carries one run. The CLI's `exec` waits for its command only
up to `--timeout` (10 minutes by default), then exits 8 while the remote
process keeps running until it ends or reaches `--execution-timeout`. So the
driver's start returns once the run exists and tracks the turn by its
sandbox process, not by the exit of `exec`. A resumed sandbox continues its
old processes, so a wake starts a harness resume only when the earlier
harness process has ended. The driver ticket still settles how short a
client wait to use, since the docs give no process id on `exec`'s output.

```text
openwiz:api-check v1
result: pass
start: daytona sandbox create --persistent --name <name> --lifecycle-timeout <duration> returns the new sandbox's id, then daytona sandbox exec <sandbox-id> --timeout <client wait> --execution-timeout <turn limit> -- <harness command> starts the agent as a sandbox process of kind exec and streams it. --timeout only limits the client wait (default 10m; when it passes the CLI stops waiting and exits 8), and --execution-timeout is the separate server-side deadline for the process. Interrupting the CLI sends the process INT, then KILL after 1s, so the driver lets the client wait expire instead. The start path returns once the run exists (driver v1 D4) and reads the turn's outcome from its tracked process, never from exit 8. A turn also ends no later than the sandbox's lifecycle timeout (see cost). The documented detached start is POST {toolboxProxyUrl}/{sandboxId}/processes, which takes an API key — https://www.daytona.com/docs/cli/sandboxes-and-resources#daytona-sandbox-exec; https://www.daytona.com/docs/cli/sandboxes-and-resources#daytona-sandbox-create; https://www.daytona.com/docs/process-execution#start-a-background-process (read 2026-11-28)
wake: daytona sandbox resume <sandbox-id> continues a paused persistent sandbox with the same boot, so its memory, disk and any harness process still running carry on. daytona sandbox start <sandbox-id> boots a stopped one with its disk and no processes. After either, daytona sandbox process list <sandbox-id> --kind exec --state running shows whether the earlier harness process is still running; if it is, the wake reaches that same turn and starts nothing. The driver runs daytona sandbox exec <sandbox-id> -- <harness resume command> only when that process has ended (a finished turn, or any start from stopped). Only a persistent sandbox can resume or start again; otherwise the API answers 409. Picking up the same conversation is the harness's own resume, not Daytona's — https://www.daytona.com/docs/linux-sandboxes#pause--resume; https://www.daytona.com/docs/cli/sandboxes-and-resources#daytona-sandbox-resume; https://www.daytona.com/docs/cli/sandboxes-and-resources#daytona-sandbox-process-list (read 2026-11-28)
stop: daytona sandbox delete <sandbox-id> removes that one run's sandbox and its storage, ending every process the run started in it and no other sandbox. daytona sandbox stop and pause only suspend it and keep its storage billed. daytona sandbox process kill <sandbox-id> <process-id> ends one process — https://www.daytona.com/docs/cli/sandboxes-and-resources#daytona-sandbox-delete (read 2026-11-28)
running: daytona sandbox process list <sandbox-id> --state running and daytona sandbox process get <sandbox-id> <process-id> report state running while the agent works, then terminal with reason and exitCode. daytona sandbox get <sandbox-id> returns the sandbox record, whose status is running, paused, stopped or deleted — https://www.daytona.com/docs/process-execution#process-states; https://www.daytona.com/docs/linux-sandboxes#lifecycle (read 2026-11-28)
cost: create starts a sandbox that bills compute, memory and operating system per second while running. Resume and start bill again from then. A stopped or paused sandbox bills storage for its disk data and saved memory, and a deleted one bills nothing, so delete stops billing. The lifetime timeout defaults to the project's lifecycle default, otherwise 300 seconds, and then pauses a persistent sandbox. Its maximum is 86400 seconds unless the organization or its plan sets another, so a turn longer than the default needs --lifecycle-timeout set at create, and no turn outlasts that limit — https://www.daytona.com/docs/billing#sandbox-billing; https://www.daytona.com/docs/linux-sandboxes#timeouts (read 2026-11-28)
login: daytona login signs the vendor's own CLI in by browser, or by device code with --device on a host without one, and saves the session in its profile. The signed-in CLI runs create, exec, resume, start, process list and get, and delete, with no key named by the driver (N2). An API key through --api-key, DAYTONA_API_KEY or daytona login --token is optional for the CLI. Only the Toolbox API's detached start takes a key, which would need the key helper (N4) — https://www.daytona.com/docs/cli/login-and-context#daytona-login; https://www.daytona.com/docs/authentication#authenticate-the-cli (read 2026-11-28)
```
