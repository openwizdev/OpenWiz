# One-tap driver install design targets

These static targets use a fictional driver, **Sparrow Sandbox**. Either entry
point leads to one Wiz thread. The passing and failing results are alternate
outcomes of the same request.

- [Phone target, 390 CSS px](driver-install-phone.png)
- [Desktop target, 1440 CSS px](driver-install-desktop.png)

## Pinned taste brief

OpenWiz mood-board public summary, revision
`94b8081cd63b5f458b4402148081e3408102d8a2`, 2026-11-02, app rubric 1.

- Hard rule — use dark surfaces.
- Explicit preferences — group content like a terminal, reserve gold for
  owner attention, give desktop more room and keep phone spacing compact.
- Observed patterns — restrained linework and quiet dividers.

Jake, 2026-11-02: use a pinned taste brief and one synthetic content packet for
UI targets ([private record](https://github.com/jparker2006/ClosedWiz/issues/640#issuecomment-6573915029)).

The [sibling Wiz thread target](add-a-driver.md) informs the outcome cards.
The [side-panel design](https://github.com/openwizdev/WizPlugins/tree/00355aa65803448c1c2c153bbe44aee614a9eac6/docs/design/needs-you)
informs the settings and thread surfaces. The
[pinned Ember styles](https://github.com/openwizdev/WizSite/blob/68e8bd31cac9755b9bb350cb3d846b5c2b248995/app/ember.css)
inform the WizMarket entry. These are public design references.

## Design specification

- **Task.** The owner chooses a driver from Settings or WizMarket and needs to
  see which step requires a decision and whether the driver is on.
- **Type.** System sans for the thread, 20/26 px headings and 15/22 px body.
  System mono at 13/18 px for commands and counts. These sizes are implementation
  targets. The PNGs do not establish font loading.
- **Colour.** Near-black ground `#0c0c0e`, panels `#17171f`, bright text
  `#f4f4f6`, subdued text `#b7b7c4`, and gold `#f5b942` for the two decisions
  that need renewed assent. Labels carry on, off, pass and fail in words.
- **Spacing.** Use 4, 8, 16 and 24 px steps, 10 px card corners and stronger
  outlines for controls than for dividers. Keep state text next to its result.
- **Phone.** Two compact entry cards share the top row. The Wiz checkpoints and
  the two alternatives read in one column with 16 px gutters. The command wraps.
- **Desktop.** An entry rail points to the thread. Shared checkpoints remain in
  order above two aligned outcome cards. The rail and result headings separate
  alternate paths without relying on colour.

The two strongest buttons correspond to two different authorizations. The key
card stays between them. The kit outcome sits below approvals so it cannot be
mistaken for another action or for permission to turn on a driver.

## Synthetic content packet

| Checkpoint | Visible copy | Guard |
| --- | --- | --- |
| Owner entry | **Settings** / **Add a driver** or **WizMarket** / **Install in Wiz**. Owner message **Install the Sparrow Sandbox driver**. | Either entry requires an explicit owner action. |
| Fetch | **Release verified** and **Unverified driver**. Separate **Continue with unverified driver**. | The release bytes passed verification. A listed or unverified driver still requires this additional yes. |
| Credential | **Protected key input** with an empty, locked field. | Show the T3 secret card only when a key is needed. Keep its value out of chat, arguments and evidence. |
| Permission | **Live check approval** / **May start a test machine** / **Run live check**. | Obtain separate approval before spending money or starting a machine. |
| Pass | **Kit passed · 5 of 5** / **Test resources stopped** / **Sparrow Sandbox is on** / **Turn off in Wiz chat**. | Only the full passing kit and cleanup can lead to on. After the successful settings write, give the exact turn-off command. |
| Fail | **Kit failed · 4 of 5** / **Wake check failed** / **Test resources stopped** / **Sparrow Sandbox is off**. | Stop and clean up after a failed check. Never offer a turn-on action. |

Turn-off command for the fictional driver:

```text
openwiz settings set drivers.sparrow-sandbox false --by 'Wiz chat'
```

The underlying order, settings mutation and cleanup conditions follow the
[driver install steps](../install-steps.md). Refusing a warning or live approval
ends with the driver off and no test resources started. Declining or timing out
the required key card also stops the sequence. A failed cleanup keeps the
driver off and cannot be reported as stopped.

| Variant | Expected display |
| --- | --- |
| Empty | Before an owner request, show only the two entry choices. |
| Zero | Refusal before the live check has zero tests and no resource cleanup claim. |
| Long | Wrap a long driver name or the turn-off command without hiding its end. |
| Sparse | For a verified, keyless driver, omit the warning and protected input. |
| Missing | Missing or incomplete kit evidence keeps the driver off with the reason. |

## Prompts and generation

Built-in Codex image generation made one target per width from the same packet.
The references informed the written colour and grouping instructions. No source
image or private input was sent to generation. Each PNG was scaled to its target
width with its aspect ratio preserved.

### Shared prompt

```text
Use case: ui-mockup. Generate a crisp, high-fidelity, fictional dark OpenWiz interface design target for one-tap driver installation. Treat it as a readable design comparison, not a screenshot or a real account. Style: dark terminal-like hierarchy, ground #0c0c0e, panels #17171f, text #f4f4f6, secondary text #b7b7c4, quiet slate rules; gold #f5b942 only for decisions requiring owner attention. Clean modern system sans, mono for kit counts and the command, clear grouping and quiet dividers. No logos, gradients, device frames, navigation chrome, decorative illustrations, account names or identifiers. Typography and real-looking controls are the focus. Use exactly this text with distinct cards in order, and no other copy:
Title "Install a driver"; quiet label "Design target".
Two alternate entry points, side by side: "Settings" with button "Add a driver"; "WizMarket" with button "Install in Wiz". Make it clear either leads to the same shared flow below.
Shared section heading "Wiz thread". Owner message "Install the Sparrow Sandbox driver".
Card "Release verified"; secondary line "Unverified driver"; separate gold button "Continue with unverified driver".
Card "Protected key input"; one empty outlined password input with a small lock icon, no dots, values or placeholders.
Card "Live check approval"; secondary line "May start a test machine"; separate gold button "Run live check".
Below these shared checkpoints, show two distinctly labeled ALTERNATIVE result cards, both within the Wiz thread. Do not imply both happened in one run.
First card: title "Kit passed · 5 of 5"; line "Test resources stopped"; state "Sparrow Sandbox is on"; instruction "Turn off in Wiz chat"; exact mono command "openwiz settings set drivers.sparrow-sandbox false --by 'Wiz chat'" (visually wrap into two or three lines as necessary without changing content).
Second card: title "Kit failed · 4 of 5"; line "Wake check failed"; line "Test resources stopped"; state "Sparrow Sandbox is off". No button in either result card. Treat verified package and unverified listing as different facts. No key value or fabricated URL. No instruction to activate before 5 of 5.
```

### Phone layout addition

```text
Independent 390 CSS px phone target. Tall portrait composition, approximately 1:2.5, full bleed with 16px internal gutters. Put the two compact entry cards side by side, then use one narrow column for all thread cards. Stack the two alternate results vertically after the shared actions with enough visual separation to make clear they are different possible outcomes. Ensure both full result cards fit within the image. Let the frame grow tall, never shrink type to fit. No device frame; no clipping or sideways scrolling.
```

### Desktop layout addition

```text
Independent 1440 CSS px desktop target. Wide 16:10 composition. Start with a roomy approximately 1160px centered surface, with the two entry cards in a compact left rail and the Wiz thread on the right. In the thread, place the shared owner message and three checkpoints in a clear top-to-bottom order, then use two equal side-by-side outcome cards with a quiet gutter. Keep the result text and complete turn-off command visible. No monitor frame.
```

## Target inspection

- **Phone, 390 × 975.** The two entry controls feed one column of shared
  checkpoints. The request ends with a period. The result cards read
  **Alternative result 1** and **Alternative result 2**. Both endings are
  visible and the turn-off command wraps at a space.
- **Desktop, 1440 × 901.** The entry rail says **Either leads to the same
  flow**. The result cards are side by side, each headed **Alternative**. The
  turn-off command wraps within the fictional driver name. Use the unwrapped
  command above for copy.
- Both targets show the warning first, the empty protected field second and the
  live-check approval third. Only the passing outcome shows an on state or a
  turn-off instruction. Both outcomes use text to report the result.

Sampled PNG text and panel pixels were checked with the image skill's contrast
helper at 4.5:1. The pairs below describe the artwork. Implementation still
needs its own browser, keyboard and accessibility checks.

| Target | Text pair | Sampled colours | Ratio |
| --- | --- | --- | --- |
| Phone | Muted warning text | `#9195a4` on `#13131a` | 6.20:1 |
| Phone | Warning action | `#000000` on `#f1af40` | 10.95:1 |
| Desktop | Muted warning text | `#ccced5` on `#17181f` | 11.25:1 |
| Desktop | Warning action | `#000000` on `#efaf3b` | 10.87:1 |
