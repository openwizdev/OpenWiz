# openwiz-cli (npx launcher)

Run [OpenWiz](https://github.com/openwizdev/OpenWiz), the open source agent factory, with one command:

```sh
npx openwiz-cli --help
```

This package holds no OpenWiz binary and has zero dependencies and no install scripts. On first run it downloads the official prebuilt release for your computer from [github.com/openwizdev/OpenWiz/releases](https://github.com/openwizdev/OpenWiz/releases), checks every byte against pinned SHA-256 digests, caches it, and runs the real `openwiz` program with your arguments. Later runs start from the cache with no network access.

Browse verified drivers, harnesses and skills at [openwiz.dev/market?ref=npm](https://openwiz.dev/market?ref=npm).

## What it checks

- **Pinned checksums.** `lib/release.json` pins the SHA-256 of each target's archive and install manifest from that release's `SHA256SUMS`, cross-checked against GitHub's reported asset digests before publishing.
- **The whole archive.** The archive's byte length and SHA-256 must match before it is opened. Every file inside must be a regular file listed in the release's `openwiz.install.v1` manifest, with the listed size, mode and SHA-256. Links, directories, PAX or GNU headers, absolute paths, `..` and unlisted or missing files are refused, and nothing is installed.
- **The cache.** Each run verifies every cached manifest-listed regular file's byte length, SHA-256 and file mode (and rejects symlinks or stray files). If anything changed or is missing, the release is downloaded and staged again.

## Supported computers

macOS on Apple silicon or Intel, and Linux on x64 or arm64 with glibc 2.34 or later. Alpine (musl), Windows and other systems get a plain refusal. You need Node 18.17 or later.

## Privacy

There is no telemetry. The only network requests are two HTTPS downloads from GitHub Releases (`github.com`, which redirects to GitHub's download host), made once per version.

## Where files go

| | Path |
| --- | --- |
| macOS cache | `~/Library/Caches/openwiz-npx/<version>/<target>/` |
| Linux cache | `$XDG_CACHE_HOME/openwiz-npx/…`, or `~/.cache/openwiz-npx/…` |
| Override | set `OPENWIZ_NPX_CACHE=/absolute/dir` |

To remove the cached builds, delete that folder. OpenWiz's own state stays where the `openwiz` program keeps it.

## What this does not do

`npx openwiz-cli` gives you the `openwiz` command only. To put OpenWiz's skills into your coding agents, tell your agent **`Install OpenWiz`**, or install the skill set pinned by the release's `wizskills.lock` with `install skills` from the installed release (step 4 of the [install guide](https://github.com/openwizdev/OpenWiz/blob/main/docs/install.md#what-happens-in-order)).

## Maintainers

- `node --test packaging/npm/test/launcher.test.mjs` runs the launcher and fake-registry dry-run tests.
- `node packaging/npm/prepare.mjs --version <0.x.y> --sha256sums <file> --package-dir packaging/npm` pins `package.json` and `lib/release.json` from a release's `SHA256SUMS`.

Licensed under Apache-2.0.
