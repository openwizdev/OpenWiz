# Usage routing cases

These synthetic scenarios give the pacing and quota fallback tests in OpenWiz spec #3492 fixed clocks and expected decisions. The fields describe test inputs in product terms. Consumers translate them to their own usage, launch and feed inputs.

## Fields

The fixture scan recognizes the `synthetic` field and lane prefixes. Strip
`syn-` from timestamps, pace labels, claim labels and event kinds before
passing those values to a consumer. Treat case ids and lane labels as opaque.

- `id` identifies the case. `syntheticClaim` maps it to pacing (B5) or quota fallback (B6).
- `syntheticRoleOrder` lists one role's preferred lane followed by its fallbacks. Start each case with the first lane as the current choice and a job already running on it. That job is separate from each new launch and any attempt or run reported by `syntheticEvent`.
- Each `syntheticSteps` entry requests a new launch at the UTC time in `syntheticAt`. When an `syntheticEvent` appears, observe it before deciding where the next launch goes. The event's `syntheticLane` is the one that hit the limit. A start refusal or run limit outcome can establish a limit even with a meter below 100%.
- `syntheticLanes` supplies overrides for that step's readings and eligibility. Each lane defaults to signed in, unreserved, 0% window use, unknown reset and no budget. `syntheticPace` supplies a classified budget reading where specified. For B6, carry the current routing choice and prior card history across steps in the same case. Lane readings are refreshed each step.
- `syntheticExpect.syntheticLaunch` is the selected lane, or `null` to wait for the next wake. `syntheticExpect.syntheticScrollCards` counts new scroll-only quota cards for that step. A value of zero means no card, and every step expects zero phone notifications. `syntheticExpect.syntheticRunningJobChanged` records whether routing moved, stopped, slowed or re-launched the existing job.
- In `syn-simulated-day`, `syntheticBudget` gives the baseline, deadline, target and margin for one lane. Treat each launch as an immediate spend of `syntheticSpendPerLaunchPoints` on its selected lane. Derive the budgeted lane's pace from its accumulated spend before each decision, using the straight line from baseline to target. Both lane meters stay in the same windows for the replay, and unrelated spend is zero.

## Claims by case

| Case | Claim | Expected behavior |
| --- | --- | --- |
| `syn-behind-over-on-pace` | B5 | The second lane gets the launch because it is behind and the first is on pace. |
| `syn-ahead-yields` | B5 | The first lane is ahead and the second has room at its target pace. |
| `syn-all-ahead` | B5 | The role waits when every lane is ahead beyond its margin. |
| `syn-no-budget-order` | B5 | The role skips its signed-out first choice and keeps the configured order of the two eligible lanes without budgets. |
| `syn-ineligible-lanes` | B5 | Being behind cannot make a signed-out, reserved or full lane eligible. |
| `syn-simulated-day` | B5 | The budgeted lane ends strictly inside its margin. |
| `syn-full-window` | B6 | A full window sends the next launch past a reserved fallback to the first eligible lane. |
| `syn-usage-limit-start-refusal` | B6 | A start refusal sends the next launch to the fallback despite the meter showing room. |
| `syn-run-limit-outcome` | B6 | A run limit outcome also sends the next launch to the fallback. |
| `syn-all-limited` | B6 | The role waits with no transition card when every lane is limited. |
| `syn-reset-and-repeat` | B6 | The full window and reset each produce one card. Repeating either reading produces zero additional cards. |

## Manual replay

At 08:00 UTC the target lane starts at 10%. Its target is 60% at 20:00, with a 5 percentage-point margin. Each launch costs 12 percentage points. Rounded pace-line values below are for reading the table. Use the unrounded line to classify pace.

| UTC | Pace line | Target lane before launch | Pace | Launch | Target lane after launch |
| --- | ---: | ---: | --- | --- | ---: |
| 09:30 | 16.25% | 10% | behind | synthetic-amber | 22% |
| 09:35 | 16.60% | 22% | ahead | synthetic-indigo | 22% |
| 13:00 | 30.83% | 22% | behind | synthetic-amber | 34% |
| 16:00 | 43.33% | 34% | behind | synthetic-amber | 46% |
| 18:30 | 53.75% | 46% | behind | synthetic-amber | 58% |

At the deadline, four launches have added 48 percentage points to the 10% baseline. The resulting 58% is 2 points below the 60% target and inside the 5-point margin.
