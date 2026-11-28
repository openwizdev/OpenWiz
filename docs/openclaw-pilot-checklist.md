# Clean-Linux OpenClaw pilot checklist

Use this checklist for [the #3003 live run][pilot] on a clean Linux machine.
The owner starts the run and makes the OpenClaw selection. Use a throwaway
repository and open ticket for the [five-check kit][kit]. Keep raw output,
process traces and local paths private.

## Install and confirm

1. Install the OpenWiz build from `main` that includes the
   [install skill wiring][wiring] and the [OpenClaw pin][pin]. Take the
   exact build/install invocation and host-selection steps from that pilot
   build's install instructions and pinned skill. Record the OpenWiz version,
   full source commit and Linux target from the build identity.
2. Read the OpenClaw entry in that build's `pins.json`. Record the driver
   repository, release tag, full release commit and pinned archive SHA-256.
   Check that the tag resolves to that commit. The expected source is
   `openwizdev/driver-openclaw`; take the exact release fields from the build's
   pin. Use the [driver-package contract][package] for the checks and install
   layout.
3. Pick OpenClaw and record the owner's single confirmation as its own
   observation. For this first-party pin, the owner's explicit pick is the
   yes. Record whether another driver prompt appeared and whether any fetched
   driver code ran before the owner's pick. After the fetch and install,
   confirm the selected driver is `$OPENWIZ_ADAPTERS/openclaw/driver`, where
   `OPENWIZ_ADAPTERS` resolves to the install's drivers directory. Record
   `drivers/openclaw/driver` in public evidence. If pin selection,
   confirmation or install fails, record the observed failure and stop the
   positive run.

## Run the kit through the installed driver

Use the kit from the selected installation and pass the installed executable
above to its `--driver` option. Take the exact kit entry point and supported
OpenClaw harness, model and any effort setting from the pilot build. The
[kit instructions][kit] document `--repo` and `--ticket` for the throwaway
ticket. Record the exit status and one result each for `version`, `start`,
`wake`, `stop` and `token`. Count the run as passing only with exit 0 and
all five checks passing. Record any skipped or missing check as unverified.

## Verify refusal of a one-byte change

1. Use a fresh disposable install context that will fetch the package. Copy
   the pinned `driver.tar.gz` and change exactly one byte in the copy while
   preserving its length. Verify the copy differs by one byte and its digest
   differs from the pinned digest. Keep the original archive, pin and both
   metadata assets intact.
2. Take the fetch invocation and controlled asset-substitution procedure
   from the pilot build. Substitute only the modified archive bytes at the
   asset delivery seam so the same fetcher still checks the original pin.
   Keep release binding and transport checks active. If the build has no
   way to deliver the substituted bytes to that verifier, record the probe
   as unverified. A refusal before the archive digest check does not prove
   rejection of the changed byte.
3. Capture the exit status or failure result and the public-safe diagnostic
   and next step. Expect an archive digest refusal, no driver invocation
   (including `version`), and no installed OpenClaw or new saved approval in
   the disposable context. Observe execution from fetch start to exit,
   including descendants and any staging paths. For example, use an exec
   trace covering child processes and show the same observation method
   detects driver execution on the successful path. Treat incomplete
   execution evidence as unverified. The refusal alone cannot establish
   that nothing ran.

## Public evidence for #3003

Replace placeholders with observations. Use public source identifiers and
install-relative paths only. Summarize diagnostics in your own words. Keep
machine and account identifiers, throwaway ticket details, credentials,
private paths and raw output out of the report.

```text
OpenWiz build: <version / full source commit / Linux target>
Driver pin: <public repository / tag / full release commit / archive SHA-256>
Installed driver: <install-relative path / install result>
Owner confirmation: <how the owner chose OpenClaw / count / any extra prompt>
Pre-confirmation execution: <observed result or unverified>
Installed-kit exit: <status>
Kit results: version <status>, start <status>, wake <status>,
             stop <status>, token <status>
Tamper input: <one byte changed / original pin and metadata retained>
Tamper refusal: <failure result / digest diagnostic and next step>
Tamper execution: <observation method / driver invocation result>
Tamper install and approval: <observed result>
Pilot outcome: <pass / fail / unverified>
```

Post the completed, reviewed summary on [#3003][pilot]. That ticket owns
the live run and its outcome.

[pilot]: https://github.com/openwizdev/OpenWiz/issues/3003
[wiring]: https://github.com/openwizdev/OpenWiz/issues/3000
[pin]: https://github.com/openwizdev/OpenWiz/issues/3001
[package]: ../contracts/driver-package.v1.md
[kit]: ../kernel/driver-kit/README.md
