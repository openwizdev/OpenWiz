# Rehearse the WizMarket live check

Use this guide to walk through the five observations in
[the owner's live-check ticket](https://github.com/openwizdev/OpenWiz/issues/3407).
For the rehearsal, read the table with the fictional listings and commit labels
below. Use paper or local notes and simulate every response. The owner will run
M11 on real accounts once the required flows are available and record the
results and commits on #3407. If a flow is unavailable, record it as pending.

## Prepare the comparison

Use `sample-loop` for publishing, `sample-driver` for installing and counting
receipts, and `sample-preset` for the factory preset. Use the same driver
listing and version for both factories' passing checks. In factory A, use an
accepted passing receipt already counted for that listing, or opt in, preview
and approve a passing receipt there first. Pin the WizMarket index at the
commit where that receipt is counted and confirm it reads **works on 1 factory**.
Record that baseline before factory B reports. Factory B is a throwaway
factory with its own independently generated random factory ID. Keep the
IDs out of the evidence notes and use A and B to describe the two factories.

## Copy to the live-check ticket

Fill in the last two columns during the owner's run. Use full commit IDs and
public links, and record observed results separately from the expectations.

| Observation | What to try and expect | Result and safe evidence | Commits |
| --- | --- | --- | --- |
| Publish | Have Wiz add a small loop and offer to publish it. Review the exact files and the filing account in the preview. Decline first and verify that no fork, branch or PR is created. On a fresh offer, give a plain yes. Expect one PR from the intended GitHub login and a passing WizMarket check. | _Decline result, account matched yes/no, PR link and check outcome_ | _Target commit and checked PR head_ |
| Install | Ask Wiz to install a verified driver and the OpenWiz team's factory preset from WizMarket, each using the named index commit. For each, inspect the exact pieces and settings to change. Decline first and verify no changes. On a fresh preview, give a plain yes and compare the actual changes with the preview. | _Listing IDs, versions and whether the changes matched_ | _WizMarket commit used for each install and installed versions or refs_ |
| Two-factory count | In B, turn sharing on and run a passing check on the same driver version as A. Review the exact receipt issue body and confirm the preview says GitHub shows the filing login. Decline a report and verify nothing is filed. Give a plain yes on a fresh preview for the report you want to file. Expect the accepted issue to close with the intake PR link. After intake merges, compare the pinned index with A's baseline and expect **works on 2 factories**. Record installs, success rate and earned rank before and after. Verify any install-count increase against its own input, such as a separately approved install report or public release download totals. An install does not count as a passing receipt. | _Receipt issue and intake PR links, validation and closure, before/after counts, success rate and earned rank_ | _Index baseline, intake merge and resulting index commits_ |
| Referral | In the owner's run, confirm CloudRoom's referral is labelled. Compare its index entry at two pinned revisions where only the referral differs and the ranking inputs are identical. Expect the same earned rank. | _Label present and earned rank at each revision_ | _Index commits with and without the referral_ |
| Sharing off | Turn sharing off and repeat a report-triggering check or install. Expect no new report issue or receipt from that action. Public downloads and reports from other factories can still affect the index. | _Sharing off, repeated action and whether a report appeared_ | _WizMarket commit at the check, and before/after receipt or index commits if compared_ |

## Walk through the example

Use `example-publish-target` and `example-publish-head` for the loop PR and
`example-install-index` for the install previews. At `example-baseline`,
`sample-driver` has one install, one pass out of two reported checks and one
reporting factory. In the rehearsal, B supplies one approved passing receipt
and a separately approved install report. At `example-after-intake`, look
for two installs, two passes out of three reported checks and two reporting
factories. The success rate goes from 50% to about 67%. If the only other
driver has the same status and stays at two passes out of four, the earned
rank moves from 2 to 1 under WizMarket's confidence-based ranking.

For the referral comparison, use `example-with-referral` and
`example-without-referral` for a fictional `sample-cloud` entry at earned
rank 3 in both. Use `example-sharing-off` for the index commit at the final
check. Treat each decline and the sharing-off case as zero new writes from
the action being checked.

The receipt or install report preview may show only the listing ID, version
or commit, pass/fail lines, date, operating system family and random factory
ID. GitHub separately shows the filing login. Check the exact preview during
the run and record only a safe summary, such as the listing ID, public refs,
check result, aggregate counts and whether the shown account matched. Keep
private identifiers, actual account details and raw check output out of the
public notes.
