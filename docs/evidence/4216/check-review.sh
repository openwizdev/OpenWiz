#!/bin/sh
set -eu

record=${1:-docs/drivers/api-checks/docker.md}
failures=0

check() {
  if grep -Eq -- "$2" "$record"; then
    printf 'PASS: %s\n' "$1"
  else
    printf 'FAIL: %s\n' "$1"
    failures=$((failures + 1))
  fi
}

test -s "$record"
check 'API disposition permits implementation' '^result: pass$'
check 'container stays available between turns' '^start: .*PID 1.*between turns'
check 'wake runs the harness with the saved session' '^wake: .*container exec <container-id> <harness> .*saved session'
check 'running follows the exec turn, including its completion' '^running: .*container top <container-id>.*exec.*(exit|finish)'

test "$failures" -eq 0
