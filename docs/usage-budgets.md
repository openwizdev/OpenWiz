# Usage targets and quota fallback

Usage targets and quota fallback are planned for OpenWiz 0.2.0 and are
still under development. The examples below use made-up readings and
illustrate the intended workflow without reading a live meter.

## Read a lane and its windows

In T3, open **Usage** on the WizBar rail. A **lane** is one harness account
on one host or one host plan. The view groups lanes by host and shows their
labels, used percentages, reset times, and any target and pace. Settings
shows the same meters beside its rows and in the account dropdown.

Each **window** is a separate limit period. For example, a synthetic lane
called **Example build** might show a five-hour window at 0% with a 15:00 UTC
reset and a weekly window at 40% with a Friday reset. The 0% is a measured
reading for the five-hour window. Check both windows before selecting an
account. Host plans can also report what remains, such as seconds or credits.

- **Unavailable** means the meter could not be read. Read the reason shown
  with the lane. For example, Cursor has no program-readable meter, and
  Antigravity has no meter outside CloudRoom.
- **Signed out** means the account needs to be signed in on its host before
  you can read its usage. Both states leave usage unknown.

CloudRoom is opt-in. Once you turn it on, its lane can report plan credits
and the available provider and account windows. With CloudRoom off, OpenWiz
skips its meters.

## Set a target and read its pace

In **Settings**, select the lane in the Usage card and set the amount, unit
and deadline. You can also ask Wiz in chat. For example, *Set the Example
build lane's weekly target to 60% by Thursday at 18:00 UTC.* Review the
saved change and use Undo in Settings or the undo instruction from Wiz if
you need to restore the prior target.

Pace compares usage with a straight line from the usage recorded when you
set the target to the target amount at the deadline. The default margin is
5 percentage points for percentage targets or 5% of the target amount for
credits, seconds or dollars.

Suppose the weekly window was at 20% when you set the 60% target. Halfway
to the deadline the expected usage is 40%, so the on-pace range is
35% through 45%.

| Example weekly usage | Pace | Effect on new launches |
| --- | --- | --- |
| 32% | `behind` | Wiz prefers the lane when it is eligible. |
| 42% | `on pace` | The lane is within the target margin. |
| 49% | `ahead` | Wiz uses another eligible entry when one has room. |

A budget is a target for routing new work. Quota limits still apply
independently. If every eligible entry is ahead, the role waits until the
next wake. A lane without a target is used in fallback order. Running work
keeps its current assignment when you edit a target.

## What happens at a quota limit

Set the role's ordered fallback list in Settings. Suppose **Example build**
is the Builder's first choice, followed by **Example backup**. If the
first choice reaches 100% in either window or a launch or run reports a
usage limit, new launches move down the list to the next eligible entry
with room. Wiz uses signed-in entries that are available for the role and
aren't marked Reserved.

Running jobs finish or wait out the limit on their original model.
When the first choice's limiting window resets and the lane is eligible
again, new launches return to it. The feed shows one scroll-only quota
card for the switch and one for the return. Neither card sends a ping.

## CLI forms

These forms describe the command when the feature is available. The
readings in this guide are illustrative.

| Command | Result |
| --- | --- |
| `openwiz usage` | Display readings and any target and pace. |
| `openwiz usage --json` | Return the same information in JSON. |
| `openwiz usage --record` | Display the readings and record them in usage history. |
| `openwiz usage --json --record` | Return JSON and record the readings in usage history. |

The command combines meters from enabled drivers with T3's cached usage
limits when T3 is the cockpit. The history write is opt-in via `--record`.
It appends one reading per lane to `.openwiz/usage/history.v1.jsonl` in the
home checkout and keeps 14 days of readings.

[Usage and quota fallback spec #3492](https://github.com/openwizdev/OpenWiz/issues/3492)
· [Settings spec #3375](https://github.com/openwizdev/OpenWiz/issues/3375)
