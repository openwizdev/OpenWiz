# Security review: the market

Ticket SE7 ([#3463](https://github.com/openwizdev/OpenWiz/issues/3463)) of spec [#3456](https://github.com/openwizdev/OpenWiz/issues/3456) (0.2.0). This is an independent review of WizMarket and the paths that read it. The reviewer is Anthropic Claude. Claude built none of the 0.2.0 WizMarket pull requests this review covers; OpenAI Codex and Google Gemini built them. The review changes no code. It files each finding as its own `needs-triage` issue in the 0.2.0 milestone.

Public-safe rule: this report names an unfixed finding only by its issue, its severity and a one-line area. The issue holds the details needed to fix it.

## What was reviewed

| Repository | Commit | What was read |
| --- | --- | --- |
| `openwizdev/WizMarket` | [`1362176a2858f13c20c28722eb728232102c8dd1`](https://github.com/openwizdev/WizMarket/tree/1362176a2858f13c20c28722eb728232102c8dd1) | `contracts/` (listing v1, v2, v3 and trust v1), `schema/`, `check/check.py`, `check/rank.py`, `check/review.py`, `intake/downloads.py`, `.github/workflows/check.yml`, `.github/ISSUE_TEMPLATE/`, `receipts/`, and the `main` ruleset |
| `openwizdev/OpenWiz` | [`e6210d7a`](https://github.com/openwizdev/OpenWiz/tree/e6210d7a) | `tools/install/drivers/fetch.py` (market listing selection, receipt binding and the install confirmation), `contracts/fetch-integrity.v1.md`, `contracts/market-publish.v1.md` |
| `openwizdev/WizSite` | [`fef7acd1`](https://github.com/openwizdev/WizSite/tree/fef7acd1) | `scripts/market.mjs` (how the index is validated and rendered on openwiz.dev/market) |

The rules checked against are WizMarket's [listing v3](https://github.com/openwizdev/WizMarket/blob/1362176a2858f13c20c28722eb728232102c8dd1/contracts/listing.v3.md) and [trust v1](https://github.com/openwizdev/WizMarket/blob/1362176a2858f13c20c28722eb728232102c8dd1/contracts/trust.v1.md) contracts, and OpenWiz's [fetch-integrity contract](../../contracts/fetch-integrity.v1.md).

Several market pieces in this ticket's scope aren't built at these commits: the v3 check ([#3386](https://github.com/openwizdev/OpenWiz/issues/3386)), shared-receipt intake ([#3390](https://github.com/openwizdev/OpenWiz/issues/3390), [#3829](https://github.com/openwizdev/OpenWiz/issues/3829)), the ranking in the index ([#3391](https://github.com/openwizdev/OpenWiz/issues/3391)), the trust check ([#3947](https://github.com/openwizdev/OpenWiz/issues/3947)) and the one-tap install ([#3972](https://github.com/openwizdev/OpenWiz/issues/3972), [#3974](https://github.com/openwizdev/OpenWiz/issues/3974), [#3975](https://github.com/openwizdev/OpenWiz/issues/3975)). For those pieces, the review read the contract and the open ticket. Findings there are design gaps to close before or while they're built.

## Threat model

| Who | What they could gain |
| --- | --- |
| A listing author (anyone with a GitHub account) | Code on users' machines; a `verified` badge or a higher rank than the item earned; a name or publisher that borrows someone else's trust |
| A report sender (anyone who can open an issue) | Counts, success rates and ranks pushed up for their own item or down for a rival |
| A publisher with a release on GitHub | A download count inflated without limit |
| Anyone with write access to WizMarket, including an automated account | Changes to listings, receipts or referrals merged without a person's review |
| Someone who controls a package's repository or release after its listing merges | Different bytes installed under an approved listing |

Out of scope: GitHub, Cloudflare and the user's own machine are trusted. The driver fetcher's archive handling belongs to SE5 ([#3461](https://github.com/openwizdev/OpenWiz/issues/3461)), and key handling to SE6 ([#3462](https://github.com/openwizdev/OpenWiz/issues/3462)). This review reads the fetcher only where it selects a market listing, binds its receipt and shows the install confirmation.

## What was checked, and how

| Scope item | How it was checked | Result |
| --- | --- | --- |
| Who can publish a listing | Read `check/check.py` (`check_tree`, `check_fields`, `check_proof`) and `check.yml`'s gate from the base revision; read the `main` ruleset through the GitHub API | The gate takes `check/` from the base revision, never from the change, and runs with a read-only token and no secrets. Publishing is by pull request. Findings: [#4854](https://github.com/openwizdev/OpenWiz/issues/4854) (merge rules), [#4858](https://github.com/openwizdev/OpenWiz/issues/4858) (publisher identity) |
| Receipts: kit receipts | Read `check_receipt`, `bind_package_receipt` and the fetcher's `bind_receipt`; compared them with listing v1, v2 and v3 | A receipt is bound to its listing id, its file name and (with a package) the package's commit and kit commit. A receipt can't be edited or deleted after merge (`changed_receipts`). Findings: [#4855](https://github.com/openwizdev/OpenWiz/issues/4855) (verified status), [#4863](https://github.com/openwizdev/OpenWiz/issues/4863) (receipt binding and currency) |
| Receipts: opt-in anonymous shared reports, forgery and replay | Read listing v3's shared-report section, `receipt.yml` and the intake tickets | Off by default and previewed before sending, as v3 says. The six fields hold no login or path. Finding: [#4856](https://github.com/openwizdev/OpenWiz/issues/4856) (shared reports and counts) |
| Install counts and success rates | Read `intake/downloads.py` and its tests, and v3's counts section | Asset ids are deduplicated and bad shapes refused. Findings: [#4857](https://github.com/openwizdev/OpenWiz/issues/4857) (release downloads), [#4856](https://github.com/openwizdev/OpenWiz/issues/4856) (report-based counts) |
| Ranking | Read `check/rank.py` and its tests against v3's ordering rules | Status first, then the Wilson lower bound, then installs, then id, as v3 says. Referrals don't enter the sort key. Finding: [#4861](https://github.com/openwizdev/OpenWiz/issues/4861) (ranking formula) |
| Referral slots and how they're marked | Read v3's `referral` field, the v1 and v2 check (which refuses the field as unknown today) and [#3391](https://github.com/openwizdev/OpenWiz/issues/3391) | No listing can carry a referral today. Finding: [#4860](https://github.com/openwizdev/OpenWiz/issues/4860) (referral slots) |
| The one-tap install path | Read `contracts/fetch-integrity.v1.md`'s one-tap row, [#3972](https://github.com/openwizdev/OpenWiz/issues/3972), [#3974](https://github.com/openwizdev/OpenWiz/issues/3974), [#3975](https://github.com/openwizdev/OpenWiz/issues/3975), trust v1, [#3947](https://github.com/openwizdev/OpenWiz/issues/3947) and spec [#3943](https://github.com/openwizdev/OpenWiz/issues/3943); read the fetcher's `market_listing` and `gate` | Not built. The planned route reuses the fetcher's checksum and manifest checks. Findings: [#4859](https://github.com/openwizdev/OpenWiz/issues/4859) (one-tap install and the trust check), [#4853](https://github.com/openwizdev/OpenWiz/issues/4853) (driver listing selection) |
| What a listing can make a user's machine run | Read the fetcher's install path, `check.py skill`, the CI skill job, and WizSite's rendering | A driver package runs after the user's yes and the fetcher's checks. On the site, every listing string is HTML-escaped, and URLs must be HTTPS. In CI, a skill's check runs as its own user, with no network, in its own PID, IPC and UTS namespaces. Finding: [#4862](https://github.com/openwizdev/OpenWiz/issues/4862) (local skill check) |

## Findings

| Issue | Severity | Area |
| --- | --- | --- |
| [#4853](https://github.com/openwizdev/OpenWiz/issues/4853) | medium | Driver listing selection on the install path |
| [#4854](https://github.com/openwizdev/OpenWiz/issues/4854) | medium | WizMarket merge rules |
| [#4855](https://github.com/openwizdev/OpenWiz/issues/4855) | medium | Kit receipts and verified status |
| [#4856](https://github.com/openwizdev/OpenWiz/issues/4856) | medium | Shared reports and counts |
| [#4858](https://github.com/openwizdev/OpenWiz/issues/4858) | medium | Listing publisher identity |
| [#4859](https://github.com/openwizdev/OpenWiz/issues/4859) | medium | One-tap install and the trust check |
| [#4857](https://github.com/openwizdev/OpenWiz/issues/4857) | low | Install counts from release downloads |
| [#4860](https://github.com/openwizdev/OpenWiz/issues/4860) | low | Referral slots |
| [#4861](https://github.com/openwizdev/OpenWiz/issues/4861) | low | Ranking formula |
| [#4862](https://github.com/openwizdev/OpenWiz/issues/4862) | low | Local skill check |
| [#4863](https://github.com/openwizdev/OpenWiz/issues/4863) | low | Receipt binding and currency |

No finding is high, so none adds a line to spec [#3456](https://github.com/openwizdev/OpenWiz/issues/3456).

An earlier audit filed two market findings that this review confirmed and did not file again: [#4286](https://github.com/openwizdev/OpenWiz/issues/4286) (low, listing text) and [#4287](https://github.com/openwizdev/OpenWiz/issues/4287) (low, the CI skill check's file system).
