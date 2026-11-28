# Hot-update worksheet proof

This is a walkthrough of a document against the five owner-run steps in
[#3892](https://github.com/openwizdev/OpenWiz/issues/3892). All inputs are
synthetic. A pass establishes that the worksheet can record the proof, not
that a live check passed.

## Cases

1. With `ask`, offer 0.2.1 over 0.2.0. Decline first, then confirm. Look for
   unchanged selection before a yes, the new healthy selection afterward,
   and a pre-swap launch that advances after the swap with its original
   start and versions. A new launch must see the new selection.
2. Have a 0.2.2 patch switch at 09:10:00 UTC and fail health at 09:10:40.
   Restore and verify 0.2.1 at 09:12:00. Check for a 120-second elapsed time
   from the switch, plus the attempted and restored versions and fallback.
3. Start on healthy 0.2.3 with a verified pulled entry naming 0.2.1.
   Discover it at 09:20:00, authorize the return under `ask` at 09:21:00,
   and verify the restored version at 09:24:00. Check for a separate
   180-second elapsed time from authorization, the selected successor,
   and whether a fix-forward issue opened.
4. Under owner-enabled `auto-patches`, offer 0.2.4 and then 0.3.0. Check
   that the patch applies without confirmation, while the minor prompts
   and leaves the selected version in place when declined.
5. Withhold a roadmap observation. Check that the sample calls it incomplete,
   carries no live identifiers, and cannot be reported as overall pass.

Recompute the outcomes from the recorded observations instead of copying
the sample's verdicts. Check that an elapsed time over 300 seconds is a
failure and an absent completion time cannot justify a pass. Check that the
live evidence destination is the owner ticket and the public summary omits
raw account, machine, process and session records.

## Red

Walked the cases against the base tree. Step 1 failed its acceptance check:
there was no worksheet to record the starting selection, consent and
running-fleet observations. Steps 2 through 5 had no evidence fields either.

## Green

| Case | Walkthrough result |
| --- | --- |
| Patch consent and continuity | The decline leaves 0.2.0 selected. The later yes selects healthy 0.2.1. The original launch progresses with the same start and pins, and a new launch reads 0.2.1. |
| Health failure | The worksheet can record the failed 0.2.2 kernel and verified 0.2.1 fallback. 09:12:00 minus the 09:10:00 switch is 120 seconds. |
| Pulled release | The worksheet can distinguish the pulled 0.2.3 from its verified 0.2.1 successor, and has space for the fix-forward outcome. 09:24:00 minus the 09:21:00 authorization is 180 seconds. Discovery is a separate field. |
| Automatic patch and minor prompt | The owner setting enables 0.2.4 with no prompt. Withholding approval for 0.3.0 leaves 0.2.4 selected. |
| Missing roadmap observation | Step 5 and the overall outcome are incomplete. The owner can share versions, elapsed time and public issue links while keeping raw evidence private. |

Both completed rollback intervals are inside the five-minute window.
A restoration at 301 seconds fails, and one without a completion time is
incomplete. The sample includes neither a claimed roadmap observation nor a
live-check result.
