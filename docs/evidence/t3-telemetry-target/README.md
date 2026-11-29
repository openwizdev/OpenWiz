# Telemetry in T3 Settings

The single Telemetry row follows Usage in the Settings view. Off has one switch. Unavailable explains that the settings file could not be read and removes the switch.

| Viewport | Off | Unavailable |
| --- | --- | --- |
| 390 × 900 CSS px | [Phone, Off](telemetry-off-390.png) | [Phone, Unavailable](telemetry-unavailable-390.png) |
| 1440 × 960 CSS px | [Desktop, Off](telemetry-off-1440.png) | [Desktop, Unavailable](telemetry-unavailable-1440.png) |

The targets use the rail, Ask Wiz box, card order and dark styling of the [WizPlugins Settings targets](https://github.com/openwizdev/WizPlugins/tree/c373d7b49fbba0422eca9647d4f66ca3b8809f30/docs/images/t3-settings-target). They show synthetic values with the role pickers closed.

The [acceptance cases](cases.md) give the starting state, the origin of the input, the visible result and the expected number of settings writes for each case. They are for the Settings UI and Wiz chat work under [#3375](https://github.com/openwizdev/OpenWiz/issues/3375) and user story 3 and E1 of [#3456](https://github.com/openwizdev/OpenWiz/issues/3456).

## Check the evidence

Run from the repository root. The browser command uses a local Chromium session through browser-harness and regenerates the four PNGs from [the static target](target.html).

```sh no-run: needs the browser harness and its capture script
browser-harness < docs/evidence/t3-telemetry-target/tests/capture.py
python3 -I docs/evidence/t3-telemetry-target/tests/check.py
```

The browser checks that the page fits, the whole row is visible and there is one Off switch or one Unavailable status. The dry run checks the four image widths and all six row states and write counts against the case table. Neither command reads or writes a settings file. The first run of the evidence check failed with the [missing-target result](red.log).
