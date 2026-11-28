# Factory room design targets

These original generated references use [synthetic sample data](brief.md#synthetic-packet-v1).
The spatial layout, lettering, attention beacon and focus outline are visual targets.
[Room spec #3870](https://github.com/openwizdev/OpenWiz/issues/3870) defines behavior,
including the 2D fallback and keyboard access. Runtime screenshots and automated
render and accessibility proofs belong to the implementation tickets.

## WizBar room · 1440 CSS px

![Dark WizBar Room view with a gold beacon, two holographic butlers at separate stations, the pull-request pipeline above and the meters and request at right.](desktop.png)

The rail highlights Room and lists Review plan under Needs you. The gold beacon
marks that attention item in the room. Station plates identify Alder as a
building Builder in Family A and Birch as a reviewing Reviewer in Family B.
The pipeline reads Build 2, Review 1, Merge 0. The meters show 5-hour 42%,
Weekly 26%, Pacer On track and Spend 12 / 20 credits. Requests shows Export notes.

## Phone room · 390 CSS px

![Single-column Room 2D view with a cyan focus outline around Review plan and stacked Stations, Pipeline, Meters and Requests cards.](phone.png)

Room is the current view and 2D identifies the fallback. Needs you comes first
and a double cyan outline indicates keyboard focus on Review plan. The
remaining cards present the same station names, roles, states, pipeline counts,
meter readings and request in a vertical sequence. All sample rows fit the
390 CSS px target width. Longer text should wrap within its card.
