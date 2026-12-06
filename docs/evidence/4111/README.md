# #4111 evidence: the loop runner guide

`check_guide.py` is this ticket's documentation check. From the repository root:

```sh no-run: needs the evidence script and fixtures in an OpenWiz checkout
python3 -I docs/evidence/4111/check_guide.py            # this checkout
python3 -I docs/evidence/4111/check_guide.py <folder>   # another checkout
python3 -I docs/evidence/4111/check_mutants.py          # each planted break must be caught
```

It reads `docs/loop-runners.md` and prints one line per failure:

1. **The page exists.** Without it, the only line is `Missing runner guide: docs/loop-runners.md`.
2. **The comparison table** has one row each for Cloudroom, T3, cron, systemd and GitHub Actions, in that order, with three filled cells. Cloudroom is `Shipped`; the others are `Planned for 0.2.0`. The last cell says what the user chooses.
3. **The distinctions** each have a sentence: the opt-in choice, the quiet check on Cloudroom, cron, systemd and T3, T3's `succeeded` as dispatch only, the explicit starter and its refusal, the marker, unmanaged objects, refusal codes and fields, and secret names. The GitHub Actions row names the UTC schedule and the explicit opt-in to UTC.
4. **The six refusal codes and both links** are present.
5. **Nothing unshipped or live:** no command example, no claim of live validation and nothing shaped like a secret value.

Exit 0 when all hold, 1 otherwise. It reads only, and opens no network connection: the link targets were opened by hand.

`check_mutants.py` plants thirteen breaks in a copy of the page held in memory, one per rule, and exits 1 unless the check reports each one exactly once.

CI does not run these. They are evidence, run by hand at each hand-back.

- `red.txt`: the check on a checkout of the base, `09ad084f`, before the page existed (exit 1).
- `green.txt`: both scripts on this branch (exit 0).
