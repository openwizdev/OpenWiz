# Context-window calibration

Maintainer-only. OpenWiz's `context` command does not run this tool.

The corpus is the public WizSkills 0.5.0 commit `cf2abfe13020661b47c47adb71afa993caaf16bf` in the Wiz home and three synthetic instruction samples in the script. The tool reads committed skill blobs. It takes no text, file or project arguments. Use a separate Python environment with OpenAI's published `tiktoken` installed.

From the OpenWiz checkout:

```sh
python3 -I tools/context-margin/calibrate.py --gpt-only
```

The GPT counter uses `o200k_base` as a GPT-family reference. The first use of tiktoken may download its vocabulary. After that, it counts text offline. The Anthropic counter sends one sample at a time as a user message to the token-count endpoint using `claude-opus-5-5`. That endpoint counts a message, including any framing counted by the vendor. Neither band is a bound on unseen text or a live measurement of a harness startup.

With `ANTHROPIC_API_KEY` available in the maintainer's environment, run the same command without `--gpt-only` to preview both bands. Pass `--write` to replace `contracts/context-window.v1.margin.json` only after both counters complete. Failed reads or writes leave the existing file available for retry.

For each sample, the band compares the counter result to the UTF-8 byte estimate rounded up. Its endpoints are the lowest and highest observed percentages, rounded outward. The output records the UTC measurement date and exact counter.

## Checkpoint evidence

The offline run on 2026-12-03 measured 23 samples with OpenAI tiktoken 0.14.0 (`o200k_base`). The GPT band was −19% to +29%. Claude remains unmeasured pending an owner run with an Anthropic API key. The preview leaves the release margin file untouched.

[Context-window contract](../../contracts/context-window.v1.md#the-estimate) · [Anthropic token counter](https://platform.claude.com/docs/en/api/messages/count_tokens) · [OpenAI tiktoken](https://github.com/openai/tiktoken)
