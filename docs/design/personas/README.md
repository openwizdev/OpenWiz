# Persona and WizBar design targets

Each generated illustration shows a compact mobile layout on the left and a wide desktop layout on the right. Light mode is on top and dark mode is below. The examples use synthetic content.

## Persona card

![Four Persona cards show Holo-butler as the selected voice, a sample line, a focused WizBar theme selector, and both audio switches off.](persona-settings.png)

**Persona card design target.** The Voice selector chooses the persona. A one-line sample sits directly below the selected voice. The WizBar theme selector follows the persona by default, as shown in the light examples. The dark examples show an independent Starship computer theme with the Holo-butler voice still selected. Sound cues and spoken updates are separate opt-ins. Both start off, with the switch thumb on the left and an “Off” label.

Stack the controls in reading order on mobile. In the wide card, align Voice and WizBar theme in the first row and the two audio controls beneath them. Use about 16 px between grouped controls on mobile and 24 px between columns on desktop. A high-contrast outline with a small gap marks keyboard focus on the theme selector in both modes.

The Settings card ticket owns the 390 px and 1440 px screenshots and the tests for saving choices and reading audio defaults. [Settings card implementation #3905](https://github.com/openwizdev/OpenWiz/issues/3905)

## Themed WizBar

![Four Starship computer WizBar panels show a focused sample review row, a running check, and the same keyboard hints in light and dark.](wizbar-themes.png)

**Themed WizBar design target.** The Starship computer palette uses cool surfaces and a blue accent. Keep the toolbar, compact row spacing, and section order consistent across color modes. Stack the sections on mobile and place them side by side on the wide layout. Use about 12–16 px of inner padding around the grouped rows. Keep the keyboard hints in the toolbar and show the focused row with a high-contrast outline in either mode.

The WizBar theme ticket owns the 390 px and 1440 px screenshots and the tests for theme selection, layout and shortcuts, and opt-in sound. [WizBar theme implementation #3916](https://github.com/openwizdev/OpenWiz/issues/3916)
