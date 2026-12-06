# Factory room acceptance cases

Use these browser cases with the fixtures and test doubles in the linked runtime tickets. Review the matrix directly against the [room spec][spec]. Runtime proofs belong to those tickets. Record real-device observations and measured frame rates only in the [live check][3921].

## Synthetic inputs

- **Owner scene.** Use one station and one working builder named Synthetic Builder. Give it ticket 101, pull request 102 and the status note `Checking the fixture` in `synthetic-owner/synthetic-factory`. Include one pull request in each pipeline lane, a usage meter, a request and a Needs-you beacon. Use fixture links and intercept navigation.
- **Phone samples.** Use a 390 px viewport and a scene under the contract's phone caps. Feed the monitor synthetic timestamps and frame rates so the outcome is independent of the runner's speed. For desktop cases use a 1440 px viewport.
- **Public showcase data.** Freeze the clock at 12:00 UTC on a synthetic date. Read at 11:55 UTC and set the four values to 120 pull requests merged all time, 7 merged in the last seven days, 5 verified drivers and 0 agents running now. Run the unavailable case separately with a missing file and with a read at 09:59 UTC.
- **Test doubles.** Observe requests to the board's tap route and stop them before delivery to Wiz. For public cases record data reads, including attempted reads the test double denies. Use only fixture data on every host.

## Browser acceptance matrix

| Case | Synthetic starting state | Exercise | Pass when | Claim and runtime proof |
| --- | --- | --- | --- | --- |
| WizBar | WizBar's board has the Room rail entry and the owner scene is ready. | Select Room in WizBar. | The embedded Room view shows Synthetic Builder and its working state in owner mode. | I3 [#3898][3898] |
| T3 Code desktop | The T3 Code desktop embedded web view hosts the fixture board at desktop width. | Open the board inside the desktop web view and select Room there. | The owner Room opens inside the desktop web view and its fixture pipeline agrees with the board's build, review and merge lists. | I3 [#3898][3898], I8 [#3921][3921] |
| T3 Connect phone | The fixture board is open in the T3 Connect Browser tab at phone width with the capped scene and 30 FPS samples. | Select Room through T3 Connect. | The embedded view uses owner phone mode and stays in 3D within its figure, draw-call and triangle caps. | I4 [#3898][3898], [#4123][4123]. Live route [#3921][3921] |
| WebGL loss | Room can open the fixture in 3D while the browser's WebGL context is available. | Force the WebGL context to become unavailable and reopen Room. | Room opens its equivalent 2D view and reports the WebGL fallback in text. | I3 [#3890][3890], [#4119][4119] |
| Sustained low frame rate | The owner scene starts in 3D phone mode. | Supply 29 FPS at 0, 1,000, 2,000 and 3,000 ms. | The 3D view stays up before 3,000 ms and switches to 2D at 3,000 ms with a frame-rate reason. | I4 [#4123][4123], [#3890][3890] |
| Reduced motion | The owner scene has a moving pipeline, and the browser preference is `prefers-reduced-motion: reduce`. | Open Room and advance the render frames. | The nonessential motion stops while the pipeline information stays visible. | I3 [#3890][3890] |
| Keyboard traversal | The owner board rail and the 2D equivalent are available. | Open Room with the keyboard and traverse the rail and Room with Tab and Shift+Tab. | Focus is visible, can move into and out of Room, and all displayed Room actions can be reached without a pointer. | I7 [#3914][3914], I3 [#4119][4119]. Room actions [#3893][3893], [#3896][3896] |
| Missing owner source | All owner inputs are available except the usage input. | Build the fixture scene and open it in 2D. | The meters section reports the usage source as unavailable with a missing-source reason and displays no zero fallback. | I3 [#3890][3890], [#4119][4119]. Producer I2 [#3891][3891] |
| Inspect | Synthetic Builder appears in both 3D and 2D. | Select the figure with the mouse in 3D, then select its equivalent by keyboard in 2D. | Both selections open the same details with the fixture status and links that each name and target the correct ticket or pull request. | I3 [#3893][3893] |
| Prioritize | Synthetic Builder's inspect panel is open and the tap test double is empty. | Activate Prioritize once for ticket 101. | The double observes exactly one board tap carrying `prioritize #101` and no other request arising from the action. | I5 [#3896][3896] |
| Public four counters | The public showcase has fresh fixture data, including the valid zero. | Load the public room. | The room shows exactly the four specified counters, including the literal 0 for agents running now, and the fixture's read time. | I6 [#3900][3900], [#3454][3454] |
| Public unavailable | The public showcase has missing data in one run and stale data in another. | Load the public room in both runs. | Each affected counter is unavailable with the missing or stale reason. The room renders no numeric substitute for it. | I6 [#3900][3900], [#3454][3454] |
| Public data boundary | The public showcase has a read recorder with traps for the owner scene and its source files. | Load each public fixture in 3D and in the 2D fallback. | `showcase/data.json` is the only data source read. Any attempted owner read fails the case even if denied. | I6 [#3900][3900], [#4119][4119] |
| Public controls | The public room has fresh or unavailable fixture data. | Inspect the room DOM and accessibility tree and traverse it with the keyboard in 3D and in the 2D fallback. | The room exposes no interactive controls, including owner inspect, approval, pause and prioritize controls, and renders no owner names or IDs. | I6 [#3900][3900], [#3896][3896] |

[spec]: https://github.com/openwizdev/OpenWiz/issues/3870
[3454]: https://github.com/openwizdev/OpenWiz/issues/3454
[3890]: https://github.com/openwizdev/OpenWiz/issues/3890
[3891]: https://github.com/openwizdev/OpenWiz/issues/3891
[3893]: https://github.com/openwizdev/OpenWiz/issues/3893
[3896]: https://github.com/openwizdev/OpenWiz/issues/3896
[3898]: https://github.com/openwizdev/OpenWiz/issues/3898
[3900]: https://github.com/openwizdev/OpenWiz/issues/3900
[3914]: https://github.com/openwizdev/OpenWiz/issues/3914
[3921]: https://github.com/openwizdev/OpenWiz/issues/3921
[4119]: https://github.com/openwizdev/OpenWiz/issues/4119
[4123]: https://github.com/openwizdev/OpenWiz/issues/4123
