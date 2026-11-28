#!/usr/bin/env bash
set -euo pipefail

PIN="${PIN:?PIN is required}"
RUST_COMPONENTS="${RUST_COMPONENTS-rustfmt,clippy}"
WITH_PYTHON="${WITH_PYTHON:-true}"
WITH_ZSH="${WITH_ZSH:-true}"
WITH_WIZSKILLS="${WITH_WIZSKILLS:-true}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON_SCRIPT="${PYTHON_SCRIPT:-$SCRIPT_DIR/../python.sh}"

tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT

task_names=()
task_pids=()

start_task() {
  local name="$1"
  shift
  (
    local started rc
    started="$(date +%s)"
    set +e
    (
      set -euo pipefail
      "$@"
    ) > "$tmpdir/$name.log" 2>&1
    rc=$?
    set -e
    printf '%s\n' "$(($(date +%s) - started))" > "$tmpdir/$name.elapsed"
    exit "$rc"
  ) &
  task_names+=("$name")
  task_pids+=("$!")
}

run_python_and_wizskills() {
  if [ "$WITH_PYTHON" = "true" ]; then
    GITHUB_PATH="$tmpdir/python.path" sh "$PYTHON_SCRIPT"
    if [ -s "$tmpdir/python.path" ]; then
      while IFS= read -r dir; do
        [ -n "$dir" ] && export PATH="$dir:$PATH"
      done < "$tmpdir/python.path"
    fi
  fi
  if [ "$WITH_WIZSKILLS" = "true" ]; then
    python3 -I tools/wizskills/install.py
  fi
}

rust_ready() {
  rustup toolchain list | grep -Eq "^${PIN}(-| |$)" || return 1
  [ -n "$RUST_COMPONENTS" ] || return 0
  local installed comp
  installed="$(rustup component list --toolchain "$PIN" --installed)"
  local IFS=,
  for comp in $RUST_COMPONENTS; do
    [ -n "$comp" ] || continue
    printf '%s\n' "$installed" | grep -Eq "^${comp}(-| |$)" || return 1
  done
  return 0
}

run_rust() {
  if ! rust_ready; then
    if [ -n "$RUST_COMPONENTS" ]; then
      rustup toolchain install "$PIN" --profile minimal --component "$RUST_COMPONENTS" --no-self-update
    else
      rustup toolchain install "$PIN" --profile minimal --no-self-update
    fi
  fi
  rustup default "$PIN"
}

run_zsh() {
  sudo DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l \
    apt-get update -qq -o Acquire::Languages=none
  sudo DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l \
    apt-get install -y -qq --no-install-recommends \
    -o Dpkg::Options::=--force-confdef \
    -o Dpkg::Options::=--force-confold \
    zsh
}

if [ "$WITH_PYTHON" = "true" ] || [ "$WITH_WIZSKILLS" = "true" ]; then
  start_task "python-wizskills" run_python_and_wizskills
fi
start_task "rust" run_rust
if [ "$WITH_ZSH" = "true" ] && ! command -v zsh >/dev/null 2>&1; then
  start_task "zsh" run_zsh
fi

failed_rc=0
for i in "${!task_pids[@]}"; do
  name="${task_names[$i]}"
  pid="${task_pids[$i]}"
  rc=0
  wait "$pid" || rc=$?
  elapsed="$(cat "$tmpdir/$name.elapsed" 2>/dev/null || echo 0)"
  echo "==> prepare-tools: $name (${elapsed}s, exit $rc)"
  cat "$tmpdir/$name.log" 2>/dev/null || true
  if [ "$rc" -ne 0 ] && [ "$failed_rc" -eq 0 ]; then
    failed_rc="$rc"
  fi
done

if [ "$failed_rc" -ne 0 ]; then
  exit "$failed_rc"
fi

if [ -s "$tmpdir/python.path" ] && [ -n "${GITHUB_PATH:-}" ]; then
  cat "$tmpdir/python.path" >> "$GITHUB_PATH"
fi
