# WizBar Usage design targets

These dark-theme raster targets support B7 of #3492 and give BG9 (#3501) a shared synthetic state at 390 CSS px and 1440 CSS px. BG9 captures the implemented view separately.

## Brief

Use the existing [WizBar Usage reference](https://github.com/openwizdev/WizPlugins/blob/2e16faa0462739f51ed12e3ff3da179304b65a22/docs/evidence/t3-rail/after-1440-usage.png) for the rail order, active Usage entry, neutral charcoal surfaces and compact running counts. Dark theme is required by #4185. The new meters use compact type, thin dividers, blue usage fills and restrained amber for attention.

The owner scans usage by host, compares the pace with each target and can find the sign-in action. Give lane labels and percentages the strongest weight after the Usage heading. Set UI text in a system sans, with tabular figures, 20–24 px headings and 14–16 px row text. Use 16 px phone insets and an 8 px spacing rhythm. Keep the desktop rail on the left, with room for aligned reset and target columns. Use a compact horizontal rail and stacked lanes on mobile. Keep the signed-out action visually distinct and keep all running counts after the lanes. This arrangement gives long labels room to wrap without breaking the association between a lane and its meter.

## Synthetic content packet

| Host | Lane | Meter | Reset (local) | Target | Pace or action |
| --- | --- | --- | --- | --- | --- |
| Local host | Claude Code · Grove | 36% used | Today, 8 PM | 40% by 7 PM | On pace |
| Local host | Codex · Atlas | 68% used | Tomorrow, 9 AM | 60% by 8 PM | Ahead |
| Local host | Cursor · Reed | Unavailable | | | No program-readable meter |
| Local host | Claude Code · Fern | Signed out | | | sign in → |
| Boat host | Sandbox plan | 24% used | Friday, 10 AM | 50% by Thursday, 6 PM | Behind |

Running agents shows 4 running, split by harness (Codex 3, Claude Code 1) and model (Sol 3, Opus 1). Producer request counts are Specs scan 5 of 59 and Agents scan 3 of 20.

BG9 should also check an empty lane list, a genuine 0% meter, a long wrapping label, a single host with a single lane, a missing reset or target, and an unavailable route. With an unavailable route, show “usage unavailable” and keep the running counts below.

## Image prompt

Use OpenAI's built-in ImageGen in Codex to create original, flat dark WizBar raster targets with the same synthetic packet above. Match the existing board's compact navigation, surfaces and running-count hierarchy. Include the four rail entries Now, Specs, Agents, Usage, with Usage selected. Use the exact packet copy. Each readable lane has one proportional blue usage bar, the labeled reset and target, and pace in words. Cursor and Fern have no usage bar. Fern's action reads “sign in →”. Place Running agents and its counts below both host groups. Use charcoal panels, off-white primary text, cool gray secondary text, and amber for attention. No branding illustration, device frame, blur, gradients or extra copy.

- Mobile at 390 CSS px: Produce a tall portrait canvas showing scrollable content, a compact single-line horizontal rail and one stack of full-width lanes. Stack reset and target information inside the lane rows so no horizontal scroll is needed.
- Desktop at 1440 CSS px: Produce a wide landscape canvas with a compact left rail and one main content column. Use a consistent grid for the lane label and bar, reset, target and pace. Keep the running summary aligned to the meters above it.

The selected phone image uses the first phone draft as a layout and copy reference. The refinement prompt asked for a taller portrait, larger body text and more vertical spacing while retaining the exact state packet and keeping the running counts below the lanes. Both outputs were resized proportionally to their intended widths. The original drafts were retained during review.

## B7 inspection and BG9 checklist

- [Mobile design target](./mobile.png) (390 × 658). Read both host headings, all five lane labels, the reset and target text, and the three pace words in one vertical flow. The sign-in action fits on the Fern row. The compact secondary copy needs the implementation's own text-size and wrapping check.
- [Desktop design target](./desktop.png) (1440 × 1025). The left rail marks Usage as selected. Meter, reset, target and pace columns align across host groups. Running agents, harness breakdown, model breakdown and GitHub request counts sit below.
- Compare each lane with the packet. Grove, Atlas and Sandbox plan have three distinct measured percentages. Cursor has the exact reason and no bar. Fern has a sign-in action and no bar. Every pace uses words as well as colour.
- Render reset times in the viewer's local time. Keep the target text attached to the correct lane when labels or dates wrap. Order headings as Usage, each host, then Running agents. Use a named meter with its used value and an accessible name for each sign-in action that identifies the lane.
- Check keyboard and touch access to the rail and sign-in action in BG9. Preserve a visible focus indicator and selected state, a generous touch target, and legibility when zoomed. Verify that the screen reader announces the reason and sign-in state and that the implemented page has no horizontal scroll at either viewport.
- Compare core raster colours in the lane panels with WCAG contrast calculations. Ratios below describe representative pixel colours in these targets. BG9 checks resolved text, indicators, focus rings, controls and native browser surfaces in the implemented view.

| Target and region | Text | Surface | Ratio |
| --- | --- | --- | --- |
| Mobile, Grove label | `#EDECEB` | `#212121` | 13.65:1 |
| Mobile, Cursor reason | `#BEBFC1` | `#212121` | 8.75:1 |
| Mobile, Fern action | `#4A9DE1` | `#212121` | 5.52:1 |
| Mobile, Sandbox pace | `#F7C729` | `#695115` | 4.72:1 |
| Desktop, Grove label | `#F1F1F1` | `#1D1D1D` | 14.92:1 |
| Desktop, Grove reset | `#9DA1A8` | `#1E1E1D` | 6.43:1 |
| Desktop, Fern action | `#4B9DEE` | `#1E1D1D` | 5.89:1 |
| Desktop, Sandbox pace | `#F8F4ED` | `#925E0B` | 5.00:1 |

The targets establish the visual hierarchy. Test browser layout, keyboard interaction and screen reader behaviour with BG9's implementation evidence.
