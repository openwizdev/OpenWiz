# Add a driver

These static design targets compare three possible outcomes of one fictional
Wiz thread. Each outcome starts from the same owner request.

## Taste brief

Source revision and rubric: OpenWiz mood board at
`94b8081cd63b5f458b4402148081e3408102d8a2`, 2026-11-02, app rubric 1.

- Hard rule: dark surfaces.
- Explicit preferences: use clear terminal-like grouping, reserve gold for
  owner attention, allow more room on desktop and keep phone spacing compact.
- Observed patterns: restrained linework and occasional dither in the
  references. Quiet dividers fit this thread.

Jake, 2026-11-02: use a pinned taste brief and coherent synthetic content for UI
targets ([private record](https://github.com/jparker2006/ClosedWiz/issues/640#issuecomment-6573915029)).

## App brief

An owner asks Wiz to prepare a driver for Pond Cloud. The thread answers whether
the host API supports the lifecycle and whether a proven driver is eligible for
publishing. The only owner action shown is the separate WizMarket offer in the
eligible outcome. A documented gap ends the request before any build.

## Design specification

- Type — system sans at 20/26 px for the thread heading and 15/22 px for
  messages. Use system mono at 12/16 px for state labels and repository names.
  These sizes are design intent for implementation.
- Colour — use the existing dark side-panel roles as a starting point. Use
  `#0c0c0e` for the ground, `#17171f` for cards, `#f4f4f6` for text,
  `#b7b7c4` for secondary text and `#2c2c38` for quiet rules. Use gold
  `#f5b942` with dark ink `#1a1200` for the owner action.
- Spacing — 4, 8, 12, 16 and 24 px steps with 10 px card corners. Keep labels
  attached to their findings and separate the offer from the proof.
- Desktop — after the request, compare the three alternative replies in
  aligned columns at 1440 CSS px. Each column reads top to bottom.
- Phone — at 390 CSS px, stack the alternatives in the same order. Use
  16 px side gutters and wrap text within each card. Keep the action in flow.
- Identity — the source-linked API check is the first Wiz response in each
  alternative. The worded decisions and proof counts carry meaning without
  colour. No card competes with the separate publish action.

The side-by-side desktop arrangement makes the alternate outcomes easy to
compare. The phone order preserves each transcript from decision to result.
Alternatives are labelled as such so they cannot read as one sequence.

## Synthetic content packet

The host is **Pond Cloud**, the candidate repository is
`example/pond-driver`, and the shared request is
**Wiz, add a driver for Pond Cloud.** The source labels in the images refer to
these illustrative destinations:

| Outcome | Ordered states and exact copy | Source label and destination |
| --- | --- | --- |
| Later | **API check · later** → **No programmable stop.** → end | [Vendor API docs](https://pond-cloud.example/lifecycle#stop) |
| Publish offer | **API check · pass** → **Start, wake and stop.** → **Driver built** from the template in `example/pond-driver` → **Proof passed · 5 of 5** with all lessons passed and the test run stopped → one separate **Publish to WizMarket** action for the owner, with the receipt | [Vendor API docs](https://pond-cloud.example/lifecycle) |
| Publishing unavailable | Same passing API check, build and proof, then the plain text **Publishing unavailable** | [Vendor API docs](https://pond-cloud.example/lifecycle) |

The source URLs use a reserved domain. They illustrate where the link sits and
what it points to. The packet has illustrative results and no host account data.
The publish offer has no effect in the image. Implementation requires explicit
owner assent and carries the receipt to publishing. A costly step or machine
start requires prior approval. Sign-in belongs to the owner.

| Variant | Expected display |
| --- | --- |
| Empty | A blank thread has no decision, build, proof or offer. |
| Zero | No programmable stop means zero driver writes and zero publish offers. |
| Long | A longer host or repository name wraps without hiding the source or action. |
| Sparse | The later reply ends at the reason and source. |
| Missing | Absent publish support gives plain status text after passing proof. An absent or failed proof has no offer. |

## Image prompts

Built-in Codex image generation, with one call per viewport. The public taste
summary is the style reference. No source image was used.

### Shared prompt

```text
Use case: ui-mockup. Generate a crisp dark OpenWiz thread DESIGN TARGET with fictional data. This is a product design comparison of three ALTERNATIVE replies to the same user request, not three events in one thread. Ground near-black #0c0c0e, cards #17171f, paper-white type, muted lavender gray secondary text, hairline slate boundaries, 10px rounded corners, gold #f5b942 only on the one owner button. Use a calm modern system sans with crisp mono for status and repository. No illustration, device frame, badges, navigation, footer, gradients, shadows or fake URLs. Type is the design. Use clean spacing and distinct card edges.

Render this text precisely, with no invented copy. Shared header "Add a driver" and subdued "Design target", then the owner bubble "Wiz, add a driver for Pond Cloud." Then three independently labelled alternate replies under a small heading "Alternative replies":
1. Heading "Later". Single API check card with "API check · later", "No programmable stop.", and a visually underlined "Vendor API docs". Stop the reply here. No build, proof or button.
2. Heading "Publish offer". API check card with "API check · pass", "Start, wake and stop.", underlined "Vendor API docs". Then "Driver built" and "example/pond-driver". Then "Proof passed · 5 of 5" and "All lessons passed · Test run stopped". Then a separate owner action area showing just one gold button labelled "Publish to WizMarket" and a small line "Includes proof receipt".
3. Heading "Publishing unavailable". API check card with "API check · pass", "Start, wake and stop.", underlined "Vendor API docs". Then "Driver built" and "example/pond-driver". Then "Proof passed · 5 of 5" and "All lessons passed · Test run stopped". End with the plain unboxed text "Publishing unavailable". No button in this branch.

Make all lettering legible. Do not put any action before proof, omit any credentials or identifiers other than the fictional driver repository, and do not depict publication, success at publishing, or any browser chrome.
```

### Phone layout addition

```text
Phone target, 390 CSS px equivalent, an independent narrow, tall, full-page composition at roughly 1:2.7. Full bleed with 16px visual gutters. Use ONE column, with the three alternate replies stacked in the specified order and separated by modest negative space. Keep the card stacks compact and use a legible 14px-equivalent scale. Allow the full page to extend below the fold and fit all content including the final status in the image. No phone shell and no extra margins outside the canvas.
```

### Desktop layout addition

```text
Desktop target, 1440 CSS px equivalent, an independent wide 16:10 composition. Center a roomy, roughly 1240px-wide thread comparison. Put the heading and shared owner bubble at the top, then three equal side-by-side columns with aligned state cards and 24px gaps. Keep the Later column intentionally short. Limit gratuitous empty space above and below the thread. The gold button sits below the proof in the middle column only. No outer monitor frame.
```

## Target review

- [Phone PNG](add-a-driver-phone.png), 390 × 1053. The alternatives stack
  without clipping. The publish action follows proof in the middle section.
- [Desktop PNG](add-a-driver-desktop.png), 1440 × 901. The alternatives read
  top to bottom in three columns. The left column ends after its source link.
- In both targets, the three API checks show underlined source labels.
  The later reply has no build, proof or publish control. Only the middle
  reply has a publish button, below the 5-of-5 result and cleanup status.
  The rightmost or final reply ends in plain text.
- In the final PNGs, sampled subdued text reads 8.36:1 on phone and 9.27:1 on
  desktop against the card surface. Sampled button text reads 10.54:1 and
  10.87:1 against the gold fill. The fill against the card reads 10.05:1 and
  9.89:1. These are spot checks of raster colours.

The raster proofs cover the visible copy and order. Browser contrast, keyboard
focus, link navigation and publishing behaviour require implementation evidence.
