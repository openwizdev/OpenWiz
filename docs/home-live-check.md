# Wiz home live-check evidence checklist

Copy this checklist into the evidence for #3442 after the prerequisite changes merge. Use one owner-run session and leave the observation blank until you check it. Record only the tested commit, elapsed duration and technical outcomes. Keep account names, identifiers, settings values, screenshots and raw logs out of public evidence.

| Check | Pass criterion | Observation |
| --- | --- | --- |
| Commit | Record the full commit of `main` under test after the prerequisite changes merge. |  |
| Standing loops | The owner's standing loops are present as loop files under the home project's `loops/` directory. Record only whether they are present. |  |
| Boot and settings | Boot Wiz from a new thread. The resulting thread is pinned, titled `Wiz` and uses the settings orchestrator row. |  |
| Elapsed Mac-off window | Start a fleet before switching off the Mac. Record elapsed hours and minutes and whether the fleet continued on the home while the Mac was off for at least eight hours. |  |
| Phone access | During the Mac-off window, open Wiz from the phone through T3 Connect. |  |
| Fresh ok lines | From the phone, confirm every installed loop has a fresh ok line in `.openwiz/home/` within its expected interval. |  |
| Quiet chat | During the same window, no fleet callback appears in the Wiz chat. |  |
| Publisher | WizRoom's snapshot is fresh during the window. |  |
| Settings backup | Make an owner-approved settings change and confirm the `openwiz/settings` branch is pushed with the change. |  |
| Watchdog recovery | Disable one loop task by hand. It recovers within the configured watchdog interval and an ok line records the recovery. |  |
| Update before yes | Offer a newer verified update or a throwaway equivalent. It waits for the owner's yes and the installed version stays unchanged while waiting. |  |
| Update after yes | Give the owner's yes. The offered update installs, and driver selection and settings remain unchanged from before the update. Record outcomes only. |  |
| Issue tracker | T3 shows the home project's GitHub issues. |  |
