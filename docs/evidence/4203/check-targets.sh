#!/usr/bin/env bash
set -euo pipefail
for entry in phone:390 desktop:1440; do
  viewport=${entry%:*}
  expected_width=${entry#*:}
  target=docs/drivers/visuals/add-a-driver-$viewport.png
  if [[ ! -s "$target" ]]; then
    echo "Assertion failed: $viewport has no PNG for review of API decision and publish gating."
    exit 1
  fi
  read -r format width height < <(identify -format '%m %w %h\n' "$target")
  if [[ "$format" != PNG || "$width" != "$expected_width" || "$height" -le 0 ]]; then
    echo "Assertion failed: $viewport must be a PNG at the stated width."
    exit 1
  fi
  echo "$viewport: PNG ${width}x${height}"
done
