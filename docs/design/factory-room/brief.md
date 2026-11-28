# Factory room design brief

Source and rubric: [Room spec #3870](https://github.com/openwizdev/OpenWiz/issues/3870), room target v1. The approved public direction calls for an original holo-butler look, calm density, keyboard-first navigation and equivalent owner information in 2D. Dark surfaces, brass attention markers and cyan focus are this target's interpretation. Recessed lighting and a quiet terminal-like rail support the room's hierarchy.

The owner scans a synthetic factory snapshot for work waiting on them. Put Needs you near the top in both views and give Review plan a visible focus ring on phone. The desktop room locates agents at stations beneath an overview of the pipeline and meters. Phone stacks the same groups in one column with wrapping inside cards. At 1440 CSS px, use a compact rail and an isometric room. At 390 CSS px, use a current-view header and a single 358 px content column.

Target typography uses a system sans serif at 22 px for the title, 16 px for section labels and 14 px for data. Use 8, 12 and 16 px spacing steps, 8 px corners, navy ground, slate panels, near-white text, brass attention and cyan keyboard focus. Give meters numbers as well as bars. Give the focused action a bright outline outside the button. Keep room labels on dark, flat surfaces. This keeps the owner task and data readable independently of the perspective artwork or colour.

## Synthetic packet v1

| Group | Sample |
| --- | --- |
| Stations | Family A, Alder, Builder, Building. Family B, Birch, Reviewer, Reviewing. |
| Pipeline | Build 2, Review 1, Merge 0 |
| Meters | 5-hour 42%, Weekly 26%, Pacer On track, Spend 12 / 20 credits |
| Requests | Export notes |
| Needs you | Review plan |

Empty: show No requests with an available board. Zero: retain Merge 0.
Long: Export notes for the accessibility verification run wraps inside the card.
Sparse: only Alder remains. Missing: Weekly says Unavailable in place of a reading.
The two targets show the baseline, with zero represented in the pipeline.

## Generation prompts

Use the built-in OpenAI image tool. Both original images use this packet and the spec as their references, with no input screenshots. Use only the synthetic labels above, plus Room, Stations, Pipeline, Meters, Requests, Needs you and Design target.

- Desktop: 1440 × 900 design target for WizBar. Calm navy and brass command room with two distinct stations and two original holographic butler figures. Keep all UI lettering on flat, readable instrument panels. Show the three pipeline stages as a left-to-right flow, a wall with all four meter values, a requests board and a distinct beacon near Review plan.
- Phone: 390 × 844 design target for the 2D fallback. Full-bleed single-column UI with Room selected, Needs you first and a clear cyan keyboard focus outline around Review plan. Use short stacked groups and compact rows. Include the same figures as text and the same pipeline, meters and request.
