# Compare two factory runs

From the repository root, reproduce the [synthetic receipt](../../contracts/fixtures/head-to-head/comparison.json)
with Python 3.9 or later.

    d=contracts/fixtures/head-to-head
    python3 -I bench/head-to-head/compare.py "$d/single.json" "$d/fleet.json" \
      --results-commit bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb \
      --link https://example.com/results

Pass the single session first and the fleet second. Supply the commit
holding both files and its public link. The [contract](../../contracts/head-to-head.v1.md)
explains coverage and missing figures. Success writes one JSON receipt to
stdout, including how many tasks of the set it compared. Invalid input exits 2 with a diagnostic on stderr. Correct the input
and retry. The command writes no files and starts no runs. A benchmark run
requires separate owner approval of its cost.

Run the offline proof with `python3 -I bench/head-to-head/test_compare.py`.
