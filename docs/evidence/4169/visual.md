# Target review for #4169

| Picture | Mobile light | Desktop light | Mobile dark | Desktop dark |
| --- | --- | --- | --- | --- |
| Persona card | Stacked controls, Follow persona, visible theme focus | Two-column controls, Follow persona, visible theme focus | Stacked controls, Starship computer override, visible theme focus | Two-column controls, Starship computer override, visible theme focus |
| WizBar | Stacked sections, blue review-row outline | Side-by-side sections, blue review-row outline | Stacked sections, cyan review-row outline | Side-by-side sections, cyan review-row outline |

The four Persona cards each show a legible Holo-butler voice selection, a synthetic sample line, a separate theme choice, and two labeled off switches. The four WizBar panels each show the same synthetic review and running rows, arrow and Enter hints, and an ordinary outline on the focused review row. The captions call the pictures design targets and link to #3905 for P2 and #3916 for P6. Those tickets own implementation screenshots and behavior tests.

```text
$ sh docs/evidence/4169/check-targets.sh
PASS: both design targets decode as PNG and have embedded images and implementation links
```
