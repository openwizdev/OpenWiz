# Privacy and integrity live check

Use this runbook for [SE10](https://github.com/openwizdev/OpenWiz/issues/3466), the E7 live check for OpenWiz 0.2.0. Record the results on SE10. The synthetic walkthrough below exercises the recording procedure.

## Before starting

- Run as the owner or authorized operator on the organization's repositories and home host after SE10's blockers are merged. Record the tested OpenWiz revision.
- Confirm GitHub access to list public repositories, manage their Actions secrets and protection rules, and create and clean up throwaway pull requests. Have an empty settings destination, a throwaway fleet target, the signed-in local harness, and the host's connection capture ready.
- Choose one approved driver, plugin and skill on verified install paths. Have their trusted package or tree pins available. Keep settings files, connection captures and installer logs private. Publish only the fields below. Use a new synthetic literal that represents no real secret or private information.

Use **Pass** for an observed match, **Fail** for an observed violation, and **Unverified** when the check could not establish what happened. Missing or partial evidence is Unverified. An observed failure makes the overall result Fail. Otherwise any Unverified result makes the overall result Unverified. Pass requires all observations for all rows, including cleanup.

## 1. Inventory and require the privacy check

At execution time, enumerate all public organization repositories, including every page. Use GitHub's returned repository and default branch display names.

```sh no-run: needs an authenticated GitHub response for the live repository inventory
gh api --paginate 'orgs/openwizdev/repos?type=public&per_page=100' \
  --jq '.[] | select(.visibility == "public") | [.full_name, .default_branch] | @tsv'
```

Check that enumeration completed successfully and yielded the expected organization and a default branch for every row. Resolve an incomplete inventory before claiming coverage. If GitHub reports a repository with no usable default branch, retain the row as Unverified. Record the inventory date and reconcile it again before reporting if the repository set or default branches changed.

For every row, inspect the active privacy caller to identify its required literals secret. Configure it privately with the approved literals and the synthetic test value. Verify secret presence by name and confirm the effective rules on that repository's current default branch require the exact `privacy` check. Record presence and requirement as observations.

## 2. Observe refusal and clean up

For each inventory row, open a throwaway PR against its recorded default branch from a fresh branch you control. Plant the synthetic literal in a harmless test change. Confirm that the `privacy` check on that PR's current head failed specifically on the planted-literal check. A passing `privacy` check is Fail. A missing check, infrastructure failure or unreadable reason leaves refusal Unverified. Close the PR without merging and delete only the branch created for the test. Verify and record both cleanup actions.

| Public repository | Default branch | Secret present | Privacy required | Planted literal refused | PR closed | Test branch deleted | Step 1 | Step 2 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| One row per inventory entry | Display name | Yes / No / Unknown | Yes / No / Unknown | Yes / No / Unknown | Yes / No / Unknown | Yes / No / Unknown | Pass / Fail / Unverified | Pass / Fail / Unverified |

A step passes for a repository only when every observation in its columns is Yes. A confirmed No is Fail. Otherwise a missing observation is Unverified. Use a public throwaway PR reference if it is safe to share.

## 3. Check fresh settings

Run `openwiz settings fill` into a new settings file using the command's supported location. Inspect the generated opt-in rows before changing any setting. Record the state of telemetry, anonymous receipts and value-meter sharing separately, plus any additional opt-in row present in the tested revision. Any row on is Fail. An expected row that is missing or unreadable is Unverified.

## 4. Observe a first fleet on defaults

Use the fresh default settings and the local driver. Start the host's own connection capture before starting the fleet. Keep it on until the observed fleet run has finished. Check that the capture covers the fleet and its child processes for the whole interval. Classify outbound connections by destination and attribution in private. SE10 expects GitHub and the harness provider. The local driver needs no separate remote host. A confirmed connection outside the expected categories is Fail. Incomplete capture or uncertain attribution is Unverified. Record only categories and whether each was seen.

## 5. Observe three verified installs

Exercise the approved install route once for each of the driver, plugin and skill. For each, observe the named package checksum or pinned-tree verification passing before the fetched content runs or is installed, then observe successful completion. Record the entry point, check type, order and outcome. Consult the [fetch-integrity contract](../../contracts/fetch-integrity.v1.md#fetch-paths) for the exact checks and fixed refusal for that route.

A matching contract refusal means verification rejected the payload. Record Fail for the successful-install observation, and record separately whether the installer stopped before execution. Sign-in, permissions, unavailable assets and other failures that prevent reaching verification are setup failures. Record Unverified for integrity in that case. An install observed to proceed before verification is Fail. When success or order cannot be established, record Unverified. Share only the fixed refusal or a brief safe classification.

## Result template for SE10

Tested revision, inventory date, and overall result. Attach the completed repository table and the results below.

| Step | Observation | Public evidence | Result |
| --- | --- | --- | --- |
| 3 | Telemetry / anonymous receipts / value-meter sharing / other opt-ins | State per row | Pass / Fail / Unverified |
| 4 | GitHub / harness provider / separate driver host / other / unattributed | Seen, absent or unknown per category, capture complete or incomplete | Pass / Fail / Unverified |
| 5 | Driver | Entry point, checksum result, verification before use, install outcome | Pass / Fail / Unverified |
| 5 | Plugin | Entry point, commit and tree check result, verification before use, install outcome | Pass / Fail / Unverified |
| 5 | Skill | Entry point, commit and tree check result, verification before use, install outcome | Pass / Fail / Unverified |

## Synthetic walkthrough

| Step | Evidence | Result |
| --- | --- | --- |
| 1 | `example-org/alpha`, default `trunk`: literals secret present and privacy required | Pass |
| 1 | `example-org/beta`, default `main`: privacy requirement unreadable | Unverified |
| 2 | Alpha: privacy refused the planted value, PR closed and branch deleted | Pass |
| 2 | Beta: privacy passed despite the planted value, PR closed and branch deleted | Fail |
| 3 | Telemetry off, anonymous receipts off, meter sharing unreadable | Unverified |
| 4 | GitHub and provider seen, outbound observation ended before the fleet finished | Unverified |
| 5 | Driver digest passed before activation, plugin tree mismatched and install stopped, skill result absent | Driver pass, plugin fail, skill unverified |

The overall result is Fail. Beta's unexpected pass is a confirmed failure. The incomplete capture and missing skill result each independently prevent a Pass even if every other observation passes.
