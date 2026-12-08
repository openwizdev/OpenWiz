# Driver rig and easy-path rehearsal worksheet

The owner fills this in for [the live check](https://github.com/openwizdev/OpenWiz/issues/3491). Keep completed worksheets, real receipts, grant evidence, account details and machine details in the appropriate private record. Use the rig for the driver kit and the home setup for the three easy paths. The example below uses invented data.

## Driver rig

Copy this block for each driver. Leave a box unchecked until you observe its condition.

| Field | Owner's record |
| --- | --- |
| Driver and throwaway ticket reference | |
| Version and full Commit checked | |
| Cost or machine start required? | Yes / no |
| Spending grant reference and scope | Recorded / missing / unnecessary |
| Receipt for this exact commit | Merged / pending / absent, with reference if present |
| First failing kit line | Record privately, or mark none |
| Listing outcome and reason | Verified / listed / unverified / later |

- [ ] Before any cost-bearing run or machine start I recorded a grant covering that action. With no grant, leave the driver listed and record **not run**.
- [ ] I signed in to the vendor myself and entered any required key through the secret card. No key or login is recorded here.

Record **pass**, **fail** or **not run** beside each kit check. Check a box only when the kit reports that check passed.

- [ ] Version check: _____
- [ ] Start: _____
- [ ] Wake: _____
- [ ] Stop: _____
- [ ] Token: _____
- [ ] I confirmed the receipt merged, matches the tested commit and shows all five passes before recording **verified**.

A deferred driver is **later** with its reason. A failed kit is **unverified** with its first failing line. A five-pass kit with a pending or absent receipt still awaits verification. A skipped run supplies no kit evidence.

## Easy paths on the home setup

Record the driver, observed result and private evidence reference beside each path.

- [ ] **One-tap install:** From Settings I selected a driver that was off. I saw it stay off through setup and the live check, then saw it turn on only after the check passed. Result: _____
- [ ] **API check first:** In Wiz chat I asked to add a driver for a host outside the roster. I saw the API check and its outcome before implementation began. On a deferred route I saw the reason and no implementation. Result: _____
- [ ] **Exactly one suggestion:** I filled the home capacity with a test fleet and observed exactly one driver-suggestion card in the feed. No push: I compared the relevant remote refs before and after the rehearsal and confirmed the suggestion caused no push. Result: _____

## Cleanup

Apply this to the rig and the easy paths, including failed or interrupted runs.

- [ ] I stopped every rehearsal run and resource it created and confirmed each vendor dashboard shows none still running.
- [ ] Billing: I checked each applicable vendor dashboard and confirmed no rehearsal resource is still accruing charges. Mark unnecessary only for a path with no billable resources.
- Cleanup result, dashboard evidence reference and any unresolved resource or billing item: _____

## Synthetic example

Example pass checked version `v1.0.0` at synthetic commit `aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa`. Example grant G-001 was recorded before the run. Version, start, wake, stop and token passed. The synthetic receipt merged at the tested commit. Cleanup shows zero test resources active and zero still billing.

| Scenario | Grant | Kit | Receipt | Listing outcome |
| --- | --- | --- | --- | --- |
| Example pass | Recorded | 5 pass | Merged for this commit | Verified |
| Example later | Not run | Not run | Absent | Later |
| Example missing grant | Missing | Not run | Absent | Listed |
| Example failed kit | Recorded | Stop failed | Absent | Unverified |

The deferred example has no supported test route. The failed example records the synthetic line `fail stop: test resource still active` and keeps cleanup open until the resource and its billing are confirmed stopped. In the passing easy-path example, the test driver stayed off until the check passed, the API assessment appeared before any implementation, and one suggestion appeared while the synthetic remote refs stayed unchanged.
