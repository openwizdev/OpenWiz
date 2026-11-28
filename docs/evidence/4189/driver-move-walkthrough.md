# Synthetic driver move walkthrough

This manual proof covers P7 groundwork. Walk the published checklist as the
builder and reviewer. Existing package checks validate release assets and
receipts. They cannot tell a reviewer whether an original verdict carries.

## Expected decisions

- A current verdict and equal driver trees carry the driver verdict. Review
  the destination CI and packaging separately.
- A current verdict and a changed `driver` file require a re-check of the
  driver change as well as review of destination CI and packaging.
- A verdict on an older source head stays in the history. Even if the
  imported driver tree matches it, request a fresh driver review.
- The handoff identifies the existing listing and links the pending live
  check. The eventual receipt binds the destination release commit and kit.

## Before

Manual walkthrough failed at the carry-over assertion. With no move
checklist, the reviewer had no documented steps to establish which two
trees to compare or which head made a verdict eligible.

## After

A temporary Git repository held two source heads and three destination
heads. The destination moved the executable to the root and added a
packaging file. Comparing `git ls-tree -r` entries gave these results:

- Current verdict and identical driver entries: carry.
- Current verdict and changed driver blob: re-check.
- Older verdict and identical driver entries: fresh driver review.

The handoff example identifies the same existing listing at both ends,
links the pending live check and binds the future receipt to the exact
destination release and kit. This walkthrough used synthetic data.
