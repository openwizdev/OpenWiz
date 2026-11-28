# Market listing design targets

[Phone at 390 CSS px](phone.png) · [Desktop at 1440 CSS px](desktop.png) · [Generation prompts](prompt.md)

The pinned taste source is WizSite at `7eed8be7868df91fad4d24701059b4143910d181`, the public reference used by the companion Market search targets in #4107. Keep the existing site design and readable links. The reference uses warm charcoal, ivory text, coral actions and link underlines, and quiet borders. The Market page uses a compact status marker and restrained panels. These patterns guide the detail view. [Site CSS](https://github.com/openwizdev/WizSite/blob/7eed8be7868df91fad4d24701059b4143910d181/site.css) · [Market reference](https://github.com/openwizdev/WizSite/blob/7eed8be7868df91fad4d24701059b4143910d181/docs/evidence/speed/fonts/market-390x844.png)

A visitor checks the driver's provenance before installing it. Show status and dated receipts close to the title and give installation one primary action. This packet uses synthetic data throughout.

## Shared content packet

| Field | Value |
| --- | --- |
| Breadcrumb | Market / Driver |
| Title | Lantern Workspace Synchronization and Receipt Archive |
| ID | `lantern-workspace` |
| Status | Verified |
| Description | Sync workspace files and keep a local receipt archive. |
| Repository | [example/lantern-workspace](https://example.com/lantern-workspace) |
| Release | [v1.2.0](https://example.com/lantern-workspace/releases/v1.2.0) |
| Receipt | [Workspace synchronization and receipt archive compatibility check](https://example.com/synthetic-index/commit-1/receipts/lantern-workspace/compatibility) · Nov 24, 2026 |
| Earlier receipt | [Release package verification](https://example.com/synthetic-index/commit-1/receipts/lantern-workspace/package) · Nov 18, 2026 |
| Metrics | 0 installs · Success rate unavailable · Works on 2 factories |
| Install line | `Wiz, install lantern-workspace from WizMarket` |
| Action | Install in Wiz |
| Copy confirmation | Paste this into your Wiz chat |

The two receipt URLs illustrate links pinned to a single synthetic index revision. The zero counts installs, and the factory figure describes receipt coverage. Missing success-rate data displays as unavailable.

## Alternate states

- **Paper Relay**, driver, `paper-relay`. Show **Unverified**, **Receipt has expired**, and **Since Nov 20, 2026** together. With no receipt, show **Receipt unavailable**. Keep the install action and use the Paper Relay ID in the install line.
- **Margin Notes**, skill, `margin-notes`. Show **Experimental** in words and explain that verification is pending. Keep the install action and use the Margin Notes ID in the install line. Omit driver-specific package fields.
- **Quiet Queue**, link-only service. Show **Listed** and **Referral**. Use [Sign up](https://example.com/quiet-queue) as the action. Omit the install panel and absent driver fields.
- With one receipt, render one row. With zero, show **Receipt unavailable**. A missing rate remains unavailable and a reported zero installs stays visible.

## Layout specification

Reuse Geist and Geist Mono from the pinned site. Use 44/48 px type for the desktop title and 30/34 px on phone, 16/24 px body type, and 14/20 px mono type for the install line and dates. Use the existing warm canvas `#1b1916`, panels `#221f1b`, ivory `#f3eee8`, muted `#c8c0b8`, coral `#ff8f80`, and orchid focus outline `#d9afe8`. Use 8, 16 and 24 px spacing steps, 16 px panel corners and a 44 px minimum action height.

At 1440 CSS px, use a centered shell with the title above an evidence column and a narrower install column. At 390 CSS px, use 16 px gutters and stack title, provenance, receipts and install in reading order. Wrap the long title and receipt labels naturally. Allow a break within long identifiers and keep the install line selectable with its exact underlying text. Keep dates with their receipt and preserve link underlines on wrapped lines.

Putting provenance ahead of installation in document order lets a visitor assess the driver first. The desktop rail keeps the action in view while the phone stack gives links and the install line the full content width. The design uses one action and avoids duplicating the install panel.

## Visual inspection

Both targets were generated with the built-in OpenAI image tool and resized proportionally. On the phone, the full title and long receipt label wrap within the image and both dates remain readable. On desktop, the title and status lead into the two-column layout, with the install action prominent on the right. Both show the same repository, release, receipts, dates and metrics. The site palette gives muted text on panel 9.13:1 contrast and dark button text on coral 7.93:1, measured from the specified flat colors. Browser font loading, focus, link targets, clipboard behavior and actual overflow are checked in #3516.

### Known differences from the packet and reference

- The phone raster repeats the install line in a heading above the selectable-line treatment. Render it once from the packet. Its gutters are wider than specified.
- The desktop install panel stretches below the button and leaves empty space. Size it to its contents.
- Both images approximate the site header and say **Sign In**. The desktop adds a GitHub badge with an illustrative **8**. Reuse the existing header component and its content. Both images depict the state before copying, so the packet's confirmation is absent.
