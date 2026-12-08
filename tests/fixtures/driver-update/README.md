# CloudRoom driver update fixture

Copy `before/install/state/owner-settings.json` into `state/` under the scratch
install root. It is the installer's existing synthetic owner-settings sentinel.
Copy the contents of `before/project/` into the scratch project. Its
`docs/agents/fleet.md` has an ordered Roster and `docs/agents/host.md` selects
`cloudroom`. If the proof reads the project through Git, commit those two
files to its synthetic default branch.

Use the same snapshot after a successful activation and after a failed fetch.
Pass the two scratch roots to the checker from the repository checkout.

```sh
python3 -I tests/fixtures/driver-update/check.py "$install_root" "$project_root"
```

The checker reads the three files and compares their bytes with the
corresponding files in `expected/`. An unreadable, missing or changed file
reports a mismatch and exits 1. Run the offline fixture proof with
`python3 -I tests/fixtures/driver-update/test_snapshot.py`.
