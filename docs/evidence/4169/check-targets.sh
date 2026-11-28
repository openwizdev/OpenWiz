#!/bin/sh
set -eu

targets=docs/design/personas
captions="$targets/README.md"
for target in persona-settings.png wizbar-themes.png; do
    if ! test -s "$targets/$target" || ! identify -quiet "PNG:$targets/$target" >/dev/null 2>&1; then
        printf 'FAIL: missing or unreadable PNG: %s\n' "$target"
        exit 1
    fi
    if ! grep -Fq "]($target)" "$captions"; then
        printf 'FAIL: caption does not embed %s\n' "$target"
        exit 1
    fi
done

for ticket in 3905 3916; do
    if ! grep -Fq "](https://github.com/openwizdev/OpenWiz/issues/$ticket)" "$captions"; then
        printf 'FAIL: missing implementation link: #%s\n' "$ticket"
        exit 1
    fi
done

printf 'PASS: both design targets decode as PNG and have embedded images and implementation links\n'
