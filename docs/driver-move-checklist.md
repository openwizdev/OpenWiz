# Moving an open driver pull request

Use this checklist for the OpenClaw pilot and later driver moves under
[spec #3027](https://github.com/openwizdev/OpenWiz/issues/3027). The
[driver package contract](../contracts/driver-package.v1.md) defines the
destination layout and release evidence.

## Builder handoff

- Record the source and destination pull request links, the full source head
  before closing, the imported pull request's full head, and a link to the
  last recorded verdict with its decision and full verdict head. Record when
  a verdict is missing or stale.
- Import the source branch's driver-folder history. Map source commits to
  imported commits and compare each original author name and email with
  `git show -s --format='%an <%ae>' <commit>`. Record the mapping and result.
  Rewritten commit IDs are expected when the folder moves to the root.
  Keep kernel-only CI, release-list and import changes out of the move.
- Put the source link and comparison evidence on the destination PR. Link
  back to it from the source PR with the last verdict and its head, then close
  the source PR unmerged. Comment on the source ticket and pending live-check
  ticket with the destination repository and release so the planner can
  re-point them.
- Record the existing WizMarket listing ID, the pending live-check ticket
  link, and the destination release tag and exact commit once known. Run the
  five-check kit on that release. Hand its passing receipt to WizMarket for
  review on the existing listing's v2 update. Match the receipt's driver
  repository and full commit and its kit commit to the package block.
  Keep verification pending until the matching live receipt is reviewed.

## Reviewer comparison

1. Read the original verdict and verify that its full head equals the source
   PR head recorded for the move. A missing or older-head verdict needs a
   fresh driver review.
2. Compare the source driver folder **at the verdict head** with the same
   driver files **at the exact destination PR head**. In a Git object store
   containing both commits, read the source tree ID with
   `git rev-parse --verify "<verdict-head>:adapters/<name>"`. If the
   destination contains an equivalent subtree, read its tree ID the same
   way. If the driver moves to the repository root, use
   `git ls-tree -r "<verdict-head>:adapters/<name>"` and
   `git ls-tree -r <destination-head>`. Compare driver-relative paths,
   modes, object types and blob IDs. Include driver additions, removals,
   tests and fixtures. Identify new CI and packaging paths separately and
   review them, including any changes to shared files such as the README.
   Record both identities or inventories. An unreadable or incomplete
   comparison cannot support carry-over.
3. Carry the original verdict for unchanged driver files when both checks
   pass. Re-check any driver differences. Review destination CI and
   packaging in every case, and record the outcome against the exact
   destination head.

## Synthetic example

The links and Git labels here are fictional. In a real handoff, record full
object IDs. The [source PR](https://example.com/kernel/pull/41) is at
`S2`, and the [destination PR](https://example.com/driver-demo/pull/7)
imports the driver into its root. The builder records source-to-import
commit mappings `S1 → I1` and `S2 → I2` and confirms both author names
and emails match.

| Verdict head | Source PR head | Destination PR head | Driver comparison | Decision |
| --- | --- | --- | --- | --- |
| `S2` | `S2` | `D1` | Driver paths and Git entries match after mapping the folder to root. | Carry the driver verdict. Review new CI and packaging. |
| `S2` | `S2` | `D2` | `driver` has a different blob ID. | Re-check the driver change. Review new CI and packaging. |
| `S1` | `S2` | `D3` | Entries match `S1`, the older verdict head. | Record the stale verdict. Review the driver at `D3`, plus CI and packaging. |

For the first row, the handoff records the source verdict as
[`APPROVE` at `S2`](https://example.com/kernel/pull/41#verdict),
its carry-over to `D1`, the existing WizMarket listing ID
`demo-cloud-agents` and the [pending live-check ticket](https://example.com/kernel/issues/52).
The planned release is `v1.0.0`. Once the exact release commit is known,
the live check uses that commit and the package's pinned kit. Its receipt
goes to the v2 update for `demo-cloud-agents`.
