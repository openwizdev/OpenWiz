# Driver suggestion card design targets

These PNGs describe the intended feed layout using synthetic drivers. See
[#3474](https://github.com/openwizdev/OpenWiz/issues/3474) for the product scope,
[#3489](https://github.com/openwizdev/OpenWiz/issues/3489) for suggestion rules
and [#3414](https://github.com/openwizdev/OpenWiz/issues/3414) for the board integration.

## Taste brief

Pin the public [Needs you brief and targets](https://github.com/openwizdev/WizPlugins/tree/00355aa65803448c1c2c153bbe44aee614a9eac6/docs/design/needs-you)
as the board reference for this ticket. The approved public plan identifies the
two cause states and specifies a quiet, scroll-only card. The underlying private
grill and mood-board revision were unavailable for direct verification.

- **Hard rules.** Use the dark board surface. Keep the card in the feed and out of the owner-action count. Up to three eligible rows, with a proof label and explicit action per row.
- **Expressed preferences.** Follow the public board brief's restrained chrome, compact phone layout and open space on desktop. Limit amber to the existing attention role.
- **Observed patterns.** The board targets use aligned left edges, subtle separators and neutral raised rectangles. Their rail stays compact when horizontal space is scarce.

## Design specification

The owner scans Needs you to learn why a builder cannot start and see where to
review a driver. In a live feed the card sits below owner-action items. The
artwork places the two alternative trigger states vertically for comparison.

- Use a compact system sans. Set the view heading at 20 px semibold, card heading at 16 px semibold, driver names and actions at 14 px, and proof labels at 12–13 px. Allow 1.4 line height. The PNG cannot establish the browser's loaded font.
- Use the board's `#161616` ground and `#222222` card surface, with `#ededed` primary and `#b7b7b7` secondary text. Keep the cause and actions legible without colour. Underline actions and reserve `#fc8c45` for the board's attention role.
- Use 8 px card radii, 12–16 px padding and aligned dividers. No overlay. Keep each row at least 44 px high and give the action its own space.
- At 390 CSS px use a 45 px icon rail, 12 px gutter and one column. Stack the action under the driver name and proof label. At 1440 CSS px use a 128 px labelled rail and a roughly 760 px feed column with actions trailing.
- On review against the brief, making the full trigger sentence the card's title keeps the reason ahead of the choices. Stacked phone actions preserve reading order and leave room for longer labels. A neutral surface and links keep the card quieter than an approval.

## Synthetic content packet

Packet version 1. The proof labels describe synthetic cases only.

| State | Exact card heading | Driver | Proof label | Exact action | Tap destination |
| --- | --- | --- | --- | --- | --- |
| Home full, no eligible overflow | Home is full | Alder | Verified | Turn on Alder | Wiz chat with the turn-on request for installed Alder |
| Home full, no eligible overflow | Home is full | Birch | Verified | Install Birch | Wiz chat via Birch's WizMarket install entry |
| Home full, no eligible overflow | Home is full | Cedar | Unverified | Install Cedar | Wiz chat via Cedar's WizMarket install entry |
| Builder choice and all fallbacks exhausted | Builder quota exhausted | Birch | Verified | Install Birch | Wiz chat via Birch's WizMarket install entry |

The sentences sent by an explicit owner action are `turn on the Alder driver`,
`install the Birch driver` and `install the Cedar driver`. An install entry with
an unverified listing follows the existing explicit confirmation and live check.
The tap destinations are design annotations. The PNGs have no interactive links.

- **Empty.** Zero eligible choices leaves the feed without a suggestion card. **Zero.** A suggestion adds zero to the owner-action count.
- **Long.** Replace Cedar with Cedar Compatibility Sandbox and wrap the driver name and action within the row.
- **Sparse.** The quota case has one eligible row, with natural card height.
- **Missing.** With no positive trigger signal, omit the card. Without current verification, use the supplied unverified state where the listing remains eligible.
- **Guards.** Exclude Reserved accounts, intentionally disabled drivers and drivers that cannot serve the role. Rank eligible installed-but-off first, then verified listings before others, using market rank within a proof state. Show one scroll-only card per active cause until it clears. Reading or scrolling sends no ping, install, enable or settings write.

## Generation prompts

**common**

```text
Use case: ui-mockup. Make a flat, crisp design target for a quiet scroll-only driver suggestion in the dark WizBar Needs you feed. Output clean edge-to-edge screenshot-like artwork with no device, perspective, photography, texture, logos, badges, bells, notification banners, dialogs, switches, counts, shadows or filler text. Use neutral charcoal #161616 ground, flat #222222 card panels, #ededed primary text and readable #b7b7b7 secondary text, system sans and 8px panel corners. Show a restrained vertical navigation rail and a single feed column. At top of feed render exactly "Needs you" as section heading. Below, render two distinct vertically stacked alternative-state cards. Card one heading exactly "Home is full"; exactly three rows in this order: "Alder" with "Verified" and underlined "Turn on Alder"; "Birch" with "Verified" and underlined "Install Birch"; "Cedar" with "Unverified" and underlined "Install Cedar". Card two heading exactly "Builder quota exhausted"; exactly one row: "Birch" with "Verified" and underlined "Install Birch". Use case-sensitive text exactly, with no quotes on the artwork. Keep every action visually associated with its own row, using subtle neutral dividers, readable text sizes and generous line height. Under the feed heading, use a tiny subdued "Design target" caption once to distinguish these adjacent alternate scenarios from a live feed. The art depicts stages before any tap.
```

**phone**

```text
Phone composition at 390 CSS px. Output tall portrait with a 45px icon-only rail and 12px gutter. Use four simple line icons, top icon selected with a neutral fill, no numerals or text in the rail. Use one feed column extending nearly to the right edge. Within each row put the name and proof label on the first line, with its underlined action on a second line. Keep both complete cards visible above the bottom with generous margins and no clipping.
```

**desktop**

```text
Desktop composition at 1440 CSS px. Output wide landscape with a 128px labelled rail showing, in order, exactly "Needs you", "Specs", "Agents", "Usage"; a neutral fill selects Needs you. Align a roughly 760px feed column beside the rail with quiet space on the right. Use name and proof at the leading edge of each row and the underlined action right-aligned in the same row. Keep the two complete panels close to the header and leave open space below.
```

The phone and desktop prompts each append their composition paragraph to the
common prompt. Generation route is the built-in Codex image tool. The public
Needs you reference supplies layout and colour roles through the written brief.

## Export and inspection

- [Phone PNG](driver-suggestion-phone.png), 390 × 582. The first card shows all three rows and their actions beneath the proof labels. The second shows the quota state and its single row. Both cards fit the column without clipping.
- [Desktop PNG](driver-suggestion-desktop.png), 1440 × 1025. The same four rows present trailing actions. The rail and feed are wider than the nominal design specification in the generated raster. Use the board's layout metrics for implementation.
- Both exports have a neutral selection, visible underlines and readable proof text. The intended primary and secondary token pairs on the card measure 13.59:1 and 7.93:1 in the WCAG contrast helper. Raster colours vary. Browser contrast, focus, tap behaviour and feed deduplication require implementation checks.
