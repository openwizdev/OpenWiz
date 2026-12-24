# Head-to-head v1

The [receipt schema](head-to-head.v1.schema.json) describes one offline
comparison of a single agent session (one harness and model) with an
OpenWiz fleet. Each arm supplies a [factory-bench.v1 result](factory-bench.v1.md#result-file).
Use the same [task set](../bench/factory/tasks.v1.json) and caps for both.
The canonical SHA-256 hash covers the caps. Both hashes must match the
local set even if they agree with each other. Input filenames are arbitrary
copies of release results. The producer verifies the version, merged links,
arm identity and actual budgets before comparing.

Join by unique task ID. Reject a foreign or duplicate ID, malformed envelope,
extra field, invalid task link, duplicate JSON key or unreadable file.
A missing task in either arm (including empty arrays) makes all metrics
unknown. Missing or invalid attempts also leave coverage unknown.
Otherwise keep only IDs with positive attempts on both sides. No pairs
means all metrics are unknown.

The receipt's tasks object counts the IDs compared and the total in the set.
Compared never exceeds total. It is zero exactly when every metric is the
common “unknown: reason”. Show both counts wherever the metrics are shown.
A task left out may still have been tried: the factory runner counts only
merged pull requests as attempts. The other arm's result on that task is
left out too.

For each arm count pass verdicts (fail and unproved contribute no passes),
take the median wall minutes (mean of the middle two for even counts),
and sum tokens and attempts. A missing or invalid figure on a paired task
makes only that arm's corresponding measure unknown. Never impute zero.
Zero tokens on an attempted task is a missing figure, because the factory
runner writes zero when it has no measurement. A reported zero for time is
taken literally, so check that it was measured before publication.

The receipt also carries the set hash, method, results_commit (40 lowercase hex
digits identifying the revision holding both inputs) and link (public HTTPS
receipt URL in the factory URL format). Each metric reads
“single: X · fleet: Y” or a common “unknown: reason” when coverage is unknown.
An unknown arm value also includes its reason. The receipt includes no
claims about savings, cost or speed. The tool refuses links containing
saved, cheaper or faster in any case. It never follows links.

See the [example receipt](fixtures/head-to-head/comparison.json) and
[local commands](../bench/head-to-head/README.md).
