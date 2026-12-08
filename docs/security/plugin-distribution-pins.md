# Plugin distribution pins

## Marketplace compatibility

The offline proof uses the BB registry at `0612c3ad53f953be8e61d38ff606544770991a18`.
It runs the registry build with synthetic entries. The build validates each
entry against v2 and validates the emitted v1 and v2 catalogs. For accepted
entries, the proof checks that both catalogs preserve `source.git`.
[Registry build](https://github.com/get-bb/marketplace/blob/0612c3ad53f953be8e61d38ff606544770991a18/scripts/build.mjs#L46-L59)

| Synthetic `source.git` fields besides `url` and `subdir` | Entry, v1 and v2 result | Meaning for install |
| --- | --- | --- |
| `range: "^0.7.0"`, `tagPrefix: "synthetic/"` | Accepted | The set of matching release tags can change. |
| `ref: "refs/tags/synthetic/v0.7.0"` | Accepted | The named tag can be moved. A branch name also identifies a movable ref. |
| `ref: "0123456"` | Accepted | The abbreviation depends on repository contents for resolution. |
| `ref: "0123456789abcdef0123456789abcdef01234567"` | Accepted | A full Git commit ID can carry the expected commit. The installer must resolve it to that exact commit. |
| Full commit `ref` with `treeSha256` | Refused | Both schemas close the Git source object to extra fields. The proposed digest has no field there. |

The ref form accepts `url`, `ref` and optional `subdir`. The range form
accepts `url`, `range` and optional `subdir` and `tagPrefix`. This leaves
no commit-specific validation or tree digest field in the entry. The registry's
separate liveness check only checks repository reachability for commit-shaped
refs. [v1 Git sources](https://github.com/get-bb/marketplace/blob/0612c3ad53f953be8e61d38ff606544770991a18/schema/marketplace.schema.json#L138-L182),
[v2 Git sources](https://github.com/get-bb/marketplace/blob/0612c3ad53f953be8e61d38ff606544770991a18/schema/marketplace-v2.schema.json#L257-L312),
[liveness check](https://github.com/get-bb/marketplace/blob/0612c3ad53f953be8e61d38ff606544770991a18/scripts/build.mjs#L399-L445)

## Installer handoff for #3460

The public WizBar entry supplies a Git URL, a subdirectory, a range and a tag
prefix. The documented marketplace install runs in the BB or Cloudroom host.
Acceptance of a full commit by the registry leaves the host's handling of
that commit and its checksum verification unobserved.
[Registry entry](https://github.com/get-bb/marketplace/blob/0612c3ad53f953be8e61d38ff606544770991a18/entries/wizbar.json),
[WizPlugins entry](https://github.com/openwizdev/WizPlugins/blob/c373d7b49fbba0422eca9647d4f66ca3b8809f30/marketplace/wizbar.json),
[WizBar install route](https://github.com/openwizdev/WizPlugins/blob/c373d7b49fbba0422eca9647d4f66ca3b8809f30/README.md#quick-start)

The fetch step needs a trusted pin binding the plugin ID, Git URL, subdirectory,
full commit and expected tree checksum. It can read that checksum from the
trusted plugin entry once the registry and host carry a checksum field. With
the current schemas, a separately trusted record keyed to that same entry and
commit would need to supply the checksum and reach the installer's fetch step.
The expected value must come from that source before the fetch. The staged
checkout supplies the actual commit and tree to compare. Both sides need the
same checksum algorithm and tree scope. Finish both comparisons in staging
before using any fetched file for a build, install or activation. On missing
or mismatched integrity input, keep the last working selection and report
`fetch integrity refused: Plugin install: marketplace/<plugin>.json`.
[Fetch integrity v1](../../contracts/fetch-integrity.v1.md#fetch-paths)

For a registry field, #3460 needs to account for both catalog schemas and the
host input. The frozen v1 catalog copies `source` and gates changes to existing
entries. The public WizPlugins revision reviewed here has a board view core
and no `t3/` install path. If the board gains a fetch, the same trusted pin
must reach its staging step before the tamper proof can exercise it.
[Registry v1 gate](https://github.com/get-bb/marketplace/blob/0612c3ad53f953be8e61d38ff606544770991a18/README.md#frozen-v1-document),
[WizPlugins tree](https://github.com/openwizdev/WizPlugins/tree/c373d7b49fbba0422eca9647d4f66ca3b8809f30),
[Board core](https://github.com/openwizdev/WizPlugins/blob/c373d7b49fbba0422eca9647d4f66ca3b8809f30/board-core/README.md)

## Reproduce offline

Set `marketplace_checkout` to a local checkout of the registry at the revision
above with its lockfile dependencies prepared. Run from the OpenWiz root.

```sh no-run: needs Node and both repository checkouts
node docs/evidence/4158/test_plugin_pins.mjs "$marketplace_checkout"
```

The proof constructs the five entries from synthetic inputs and runs the
pinned build in a temporary catalog with local Git history.
It omits the liveness stage and performs no plugin fetch, install or publication.
[Fixture inputs](../../tests/fixtures/plugin-distribution-pins/cases.json),
[Failing first run at `70227f2b`](../evidence/4158/red.txt)
