# MK17a rehearsal proof

Use the five observations in openwizdev/OpenWiz#3407 as the expected evidence
rows. The plausible failure is a guide that omits an observation, which product
tests cannot catch because they exercise the market flows, not this guide.

Before the guide, reading its Markdown evidence rows (an absent guide has zero
rows) and comparing them in order with Publish, Install, Two-factory count,
Referral and Sharing off failed with exit 1:

```text
AssertionError: expected five M11 evidence rows, found []
```

After adding the guide, the same comparison printed:

```text
Five M11 observations have evidence rows.
```

Walk through the five rows with the guide's fictional refs:

| Observation | Synthetic walk |
| --- | --- |
| Publish | Decline the first preview and tally zero writes. Give a plain yes on a fresh preview, then mark one fictional PR with a matching filing account and a passing check. Record its target and head. |
| Install | Decline each preview before simulating consent. Compare the simulated driver and preset changes with their previews at the pinned index, and count zero passing receipts from installs alone. |
| Two-factory count | Begin with one reporting factory at the baseline for the same listing and version. Decline a receipt, then approve one passing receipt from the distinct factory B. Record the closed issue and intake merge in the mock record. Compare the two pinned indexes. The separate install report adds one install. The passing receipt adds one factory and one pass. The example's Wilson lower bounds are 0.095 before, 0.150 for the comparison driver, and 0.208 after. |
| Referral | Check the label and compare rank 3 with rank 3 at the two referral revisions. |
| Sharing off | Repeat a report-triggering action and tally zero new reports from that action. |

This walk used fictional results and made no live checks, installs or posts
to WizMarket. The owner supplies those observations on openwizdev/OpenWiz#3407.
