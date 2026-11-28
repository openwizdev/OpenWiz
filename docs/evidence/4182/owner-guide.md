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

## After

PASS — B4/B7: All four CLI forms are present. Only the two record forms
write lane readings. The guide covers both meter sources, resets, targets,
sign-in, unavailable reasons and CloudRoom opt-in.

PASS — B5: The midpoint of 20% and 60% is 40%. A five-point margin gives
35% through 45%, so 32% is behind, 42% is on pace and 49% is ahead.
The five-hour 0% is a measured value distinct from either unreadable state.

PASS — B6: The example moves new launches to an eligible backup and back
after reset. Running jobs keep their model. The feed has one scroll-only
card per transition.

PASS — B8 documentation review: Both spec links resolve. The examples use
synthetic labels and a relative history path. The separate B8 live check
remains outside this review.
