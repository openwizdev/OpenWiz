# Owner guide review for #4182

Review `docs/usage-budgets.md` against stories 1–17 and B4–B8 in
[the usage spec](https://github.com/openwizdev/OpenWiz/issues/3492) and the
owner write flow in [the settings spec](https://github.com/openwizdev/OpenWiz/issues/3375).

- Read each CLI form. Check which sources it reads and which form writes history.
- Recalculate the example's midpoint and both margin boundaries. Check all
  three pace words, the measured zero, and the two unreadable states.
- Trace a new launch through the ordered fallback and back after reset.
  Check that the example preserves running work and shows one scroll-only
  card per transition.
- Follow both spec links. Check that the examples are synthetic, use relative
  paths, and make no live meter reads. B8's live check is separate.

## Before

FAIL — The owner guide is absent. An owner cannot follow the documented
target, meter, or quota fallback workflows from the guide.
