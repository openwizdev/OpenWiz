# Use a lower-cost builder with an independent reviewer

Choose a model that costs less on your plan for the Builder. This example
uses Claude Haiku through OpenCode for builds and a GPT model through Codex
for review. **Review is cross-family only when two different model families
are installed and available.** Running GPT through both tools would still
give you one family.

From the project root, run `openwiz models list` with a saved non-cloud
host. Before setup, use `openwiz models --host local`. Look for `opencode`
and `codex`. OpenWiz checks PATH for OpenCode without starting it or reading
its configuration or login. The empty model list means you must check the
model ID, effort and price with your provider.

In [the Models table](../../contracts/models.v1.md#the-models-table) in
`docs/agents/fleet.md`, replace just the Builder and Reviewer rows if you
already have a table. Keep your Orchestrator and any other roles. The
shorthand `opencode:<provider/model>` splits into `--provider opencode` and
`--model <provider/model>`. Substitute an ID and effort your setup supports.

```md
## Models

| Role | Harness | Model | Effort | `room-cli thread spawn` flags |
| --- | --- | --- | --- | --- |
| Orchestrator | Codex | Sol 6.2 | Medium | `--provider codex --model gpt-6.2-sol --reasoning-level medium` |
| Builder | OpenCode | Claude Haiku 4.5 | Medium | `--provider opencode --model anthropic/claude-haiku-4-5 --reasoning-level medium` |
| Reviewer | Codex | Sol 6.2 | Medium | `--provider codex --model gpt-6.2-sol --reasoning-level medium` |
| Small builder | follows Builder | | | |
| Fixer | follows Builder | | | |
```

Run `openwiz models show` and check both roles. This checks the saved
choices. OpenWiz currently treats the OpenCode provider's family as
unknown, so [automatic review waits](../../contracts/models.v1.md#the-cross-family-rule)
until the builder's family can be verified.
