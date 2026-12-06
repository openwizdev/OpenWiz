#!/bin/sh
set -eu

guide=docs/personas.md
if [ ! -s "$guide" ]; then
    echo "FAIL: the persona settings guide is missing"
    exit 1
fi

require() {
    if ! grep -Fq -- "$1" "$guide"; then
        printf 'FAIL: missing %s\n' "$2"
        exit 1
    fi
}

require 'holo-butler' 'P2 default persona'
require 'follows your persona' 'P2 theme inheritance'
require 'theme without changing the persona' 'P2 independent theme'
require 'Both are off by default' 'P2 audio defaults'
require 'byte for byte' 'P4 exact output guarantee'
require 'facts block and next-command line' 'P4 protected content'
require 'JSON output, records and contracts' 'P4 machine-facing output'
require 'local text-to-speech engine' 'P8 local speech'
require 'while the voice prompter is listening' 'P8 listening pause'
require 'confirm publication' 'separate sharing confirmation'
require '(../contracts/persona.v1.md)' 'public persona contract reference'
test -s contracts/persona.v1.md
echo "PASS: persona guide covers P2, P4, P8 and separate sharing"
