# Hot-update live-check worksheet

Use this worksheet for the five owner-run checks in the
[hot-update spec](https://github.com/openwizdev/OpenWiz/issues/3892). The owner
runs them on a clean machine with OpenWiz 0.2.0 installed, a fleet already
running, and authorized test releases. This worksheet is preparation.
The live result belongs on the [owner's live-check ticket](https://github.com/openwizdev/OpenWiz/issues/3939).

## Set up the record

- For each update, record the installed and offered release versions and the
  before and after `current` and `last_good` for each affected component.
  Record the versions selected for a new launch separately from the versions
  pinned by the original launch.
- Record the update setting, whether confirmation was required, and what the
  owner chose. Keep UTC timestamps and elapsed seconds together. Use the same
  clock for the start and end of each interval.
- To check for a restart, record the original launch's start time, pinned
  versions and a progress marker before the swap. Afterward, check the same
  launch's start and versions, observe it do more work, and check for a stop
  or replacement start between observations. A running indicator alone
  cannot establish continuity.
- Mark a step **Pass**, **Fail**, or **Incomplete**. An observed break is a
  fail. Missing observations are incomplete. Record an overall pass only
  after all five steps pass.

## Five steps

| Step | Before | Observe and record | Pass condition |
| --- | --- | --- | --- |
| 1. Confirm a patch | With `ask`, note the healthy selection and the running fleet's starting evidence. Offer a verified patch in the same minor version using `openwiz update --hot`. | Capture the prompt and selection while waiting for a yes. Record the yes, switch and healthy times, selected and last good versions, and both launches' observations. | Selection stays put until the yes. The patch becomes healthy and is selected for new launches. The original fleet advances on its original versions without a restart. |
| 2. Roll back failed health | Record the healthy selection and expected fallback. Under the current consent policy, apply the test patch prepared to fail a health check. | Record each affected component's switch time, attempted version, health result and time, and restored version and time. Verify the restored selection. Measure from the switch to verified restoration for each rollback. | The failed or timed-out component automatically returns to its saved `last_good` within **5 minutes (300 seconds)** of the switch, including when the original swap needed a yes. |
| 3. Return from a pulled release | Record the selected test release, installed component versions, current policy and expected fallback. Use a test pull authorized under the release grant. | Record pull discovery and the verified release record's pulled version and last good successor. Record when the return is authorized (the owner's yes under `ask`, or automatic authorization under `auto-patches`). Record the restored release and component versions, health result, verification time and fix-forward issue outcome. | The machine selects the verified, unpulled successor and its expected component versions within **5 minutes (300 seconds)** of return authorization, with healthy checks and a fix-forward issue opened. |
| 4. Apply a patch automatically and prompt for a minor | The owner opts into `auto-patches`. Record the current versions, then offer a verified patch followed by a minor. | Record the patch switch and healthy times, selection, any prompt and the same fleet observations as in step 1. Record the minor prompt and the selection with confirmation withheld. | The verified patch applies without confirmation or restart. The minor asks and leaves the selection untouched while waiting for a yes. |
| 5. Read the public roadmap | Have verified public examples of an in-progress spec and a top-voted public request to compare with the public page. | Record the public URL, the spec and request visible there, the public vote link and count, and whether any private request or business detail was exposed. | The public roadmap shows specs in progress and top public requests and exposes no private items or business details. |

Use the [hot-update contract](../contracts/hot-update.v1.md) for the two rollback
clocks. A failed restoration is a failure. Stop the attempt and record the
observed selection, preserving the fallback and running launches.

## Evidence to fill in

Use one record per step. Repeat the component line when several components
change. For step 4, record the patch and the minor as separate offers.
Use the roadmap line for step 5.

```text
Step / outcome (Pass, Fail, Incomplete):
Before / offered / selected release:
Component / before current and last good / after current and last good:
Setting / confirmation required / choice:
Discovery / authorization / selection switch / health result and time / verified restoration (UTC):
Elapsed seconds / interval measured:
Old launch start, pins and progress before and after / new launch selection:
Fix-forward issue opened / public link:
Roadmap URL / visible specs and requests / vote link and count / privacy result:
Missing observations:
```

## Synthetic completed sample

Fictional run. Times are UTC on one synthetic day. For compactness, all four
changed components in this example (kernel, one skill, one driver and one
market item) use the same version as their release. Record actual component
versions individually when they differ.

| Step | Before and choice | Observation and outcome |
| --- | --- | --- |
| 1 | 0.2.0 selected and last good, `ask`; decline at 09:02:00, then yes at 09:04:00. | Selection stayed at 0.2.0 after the decline. Switched to 0.2.1 at 09:04:05, healthy at 09:04:30 (25 s), last good 0.2.0. The original launch kept its 09:00:00 start and 0.2.0 pins, advanced from 2 to 3 tasks and had no intervening stop or replacement. A new launch used 0.2.1. **Pass** |
| 2 | Healthy 0.2.1 selected, last good 0.2.0. Owner confirmed the failing 0.2.2 offer. | The kernel switched to 0.2.2 at 09:10:00, failed health at 09:10:40 and automatically restored 0.2.1 at 09:12:00 (120 s from switch). Verified current and last good 0.2.1 for the kernel. Other components stayed on 0.2.1. **Pass** |
| 3 | Healthy test release 0.2.3 selected with owner consent, last good 0.2.1. Verified pull discovered at 09:20:00 under `ask`. | The verified record named 0.2.1 as successor. The owner authorized return at 09:21:00. The system verified healthy 0.2.1 at 09:24:00 (180 s from authorization), with last good 0.2.1. A fix-forward issue opened. **Pass** |
| 4 | 0.2.1 selected and last good. The owner enabled `auto-patches`. | Patch 0.2.4 switched at 09:30:10 and passed health at 09:30:35 (25 s), with last good 0.2.1. There was no prompt. The original launch kept its start and 0.2.0 pins, advanced from 4 to 5 tasks and had no intervening stop or replacement. The 0.3.0 minor prompted at 09:32:00. Owner declined and selection stayed at 0.2.4. **Pass** |
| 5 | Expected public examples prepared. | The public page was never observed. URL, visible entries, vote information and visibility checks are unrecorded. **Incomplete** |

Overall: **Incomplete**. Step 5 still needs its observation.

## What to put on the owner ticket

Share a public-safe summary of each outcome, selected and last good version
numbers, confirmation decisions, elapsed seconds and whether the original
fleet continued. Include verified public links for the roadmap and the
fix-forward issue when available. Name missing observations explicitly.
Keep raw logs, launch and process identifiers, machine details, private
paths and account information out of the public summary. If the roadmap
exposes a private item, report the exposure without copying the item.
