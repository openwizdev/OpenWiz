# Settings walkthrough verification

Reviewed [the walkthrough](../../settings.md) against the [settings spec](https://github.com/openwizdev/OpenWiz/issues/3375), [owner live-check plan](https://github.com/openwizdev/OpenWiz/issues/3383) and [keys spec](https://github.com/openwizdev/OpenWiz/issues/3420). All three links resolved.

| Walkthrough section | What the comparison confirmed |
| --- | --- |
| Preview and entry points | The preview links to the open owner live check. The walkthrough uses the Settings rail on T3 desktop and opens the board by hand in T3's Browser tab on the phone. |
| First open | Signed-in defaults, only the local driver enabled, empty sign-in guidance and the cross-family fallback to Waits match the settings spec. |
| Change and undo | The synthetic reviewer starts on medium, moves to high in desktop chat and to low on the phone. Undo returns it to high, matching the spec's rule to restore the preceding value and live-check steps 2–4. |
| Accounts and proposed changes | Reserved accounts stay out of dropdowns and launches. Same-family choices are disabled for reviewers. A Needs-you proposal requires owner confirmation. |
| Key setup | The button and chat both lead to T3's secret card. The key goes to the configured store, and the example includes no secret or account identifier. |
| Storage and launches | The page gives one settings file, 10 prior versions, one backup commit per change on `openwiz/settings` and the distinction between new launches and running jobs. |

The merge-base tree contained neither the walkthrough nor the live-check evidence folder. The walkthrough is a preview pending the owner run in #3383.
