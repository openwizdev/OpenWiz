# Persona settings

OpenWiz 0.2.0 defaults to **holo-butler**, a calm AI butler, and its
matching theme. In **Settings** → **Persona**, choose another preset or a
saved custom persona. The persona sets the tone and vocabulary of Wiz's
replies, human-readable CLI help and errors, and answers when you ask
Wiz about the docs.

## Choose a theme and audio

The theme follows your persona by default. You can pick a theme without changing the persona.
A theme sets WizBar's light and dark colours and optional sound cues.
WizBar keeps its layout and keyboard shortcuts.

**Sound cues** and **Spoken updates** are separate choices. Both are off by default.

- Turn on **Sound cues** to hear the selected theme's subtle cues. WizBar
  synthesizes them locally.
- Turn on **Spoken updates** to hear Needs-you pings and status lines in the
  selected persona's original voice. A free local text-to-speech engine
  reads them on your device. Speech pauses while the voice prompter is listening.

## The style-only guarantee

A persona can change the words around the facts block and next-command line.
Wiz keeps both byte for byte, including whitespace and command quoting.
If the style cannot preserve either, Wiz uses the plain presentation.
The same safety rules and agent permissions apply with every persona.
JSON output, records and contracts stay unchanged.

## Create and share a persona

Ask Wiz to draft a custom persona and matching theme from a description of
the style you want. Review the preview and confirm to save the validated
pack locally. To share it, use the separate WizMarket share flow and
confirm publication. You can select your saved persona in Settings
whether or not you share it.

See the [persona contract](../contracts/persona.v1.md) for the pack format
and preservation rules, the [Settings card ticket](https://github.com/openwizdev/OpenWiz/issues/3905)
for the controls, and the [persona spec](https://github.com/openwizdev/OpenWiz/issues/3868)
for speech and sharing.
