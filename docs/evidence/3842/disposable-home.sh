#!/bin/sh
set -u
d=$(mktemp -d); mkdir -p "$d/home/.codex"
printf '{"OPENAI_API_KEY":"placeholder-not-a-key","tokens":null,"last_refresh":null}' > "$d/home/.codex/auth.json"
snap() { (cd "$d/home" && find . -exec stat -c '%n %a %Y %s' {} \; | sort); }
run() { echo '{"accounts":[{"label":"main","harness":"codex"}]}' | env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$d/home" OPENWIZ_LOCAL_STATE="$d/state" python3 -I adapters/local/driver usage | sed -E 's/"checked_at": "[^"]*"/"checked_at": "<t>"/'; echo "exit=$?"; }
echo "codex: $(codex --version)"
snap > "$d/b1"; run; snap > "$d/a1"; cmp -s "$d/b1" "$d/a1" && echo "api-key home unchanged: yes" || echo "api-key home unchanged: NO"
rm "$d/home/.codex/auth.json"
snap > "$d/b2"; run; snap > "$d/a2"; cmp -s "$d/b2" "$d/a2" && echo "signed-out home unchanged: yes" || echo "signed-out home unchanged: NO"
echo "files in home after: $(find "$d/home" -type f | wc -l)"
echo "leftover probe dirs: $(ls "${TMPDIR:-/tmp}" | grep -c openwiz-usage)"
rm -rf "$d"
