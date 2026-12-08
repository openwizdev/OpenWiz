#!/bin/sh
set -eu
[ "$1" = --version ] && [ "$3" = --dest ] || exit 2
: > "$HOME/.synthetic-installer-ran"
mkdir -p "$4/skills/build-ticket"
printf '%s %s\n' "$WIZ_INSTALLED_COMMIT" "$WIZ_INSTALLED_TREE" > "$4/.synthetic-checkout"
