#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# A crate's proof is about the target that its source was chosen for. No step may join it to a proof about another.
source "$(dirname "$0")/steps.sh"
library=core

prove() {
  step "$@" "${logic[@]}" --checked-logic "$work/core.logic"
}

# refused TEXT COMMAND...
refused() {
  fails "${@:2}" && grep -qF "$1" "$work/errors" ||
    { echo "expected an error with: $1"; cat "$work/errors"; exit 1; }
}

# Each proof is made with `--untracked`, as `cargo rattle prove` and Bazel make theirs: a tracked step refuses most of the
# mixes below already, since it finds that a file has changed. The names have to refuse them.
library_for() {
  step interface lib "$@" "$work/lib.rt"
  prove contracts lib --untracked "$@" "$work/lib.rt"
  prove theorem lib --untracked "$@" --contracts "$work/lib.contracts" "$work/lib.rt"
}

program_for() {
  prove theorem app --untracked "$@" --interface "$work/lib.interface" --contracts "$work/lib.contracts" "$work/app.rt"
}

verdict() {
  prove verdict app --fuel 0 --no-fallback "$work/lib.theorem" "$work/app.theorem"
}

step logic core "${logic[@]}"

echo 'pub mod part;' > "$work/lib.rt"
echo 'pub fn get() -> u8 { 7 }' > "$work/part.rt"
echo 'fn main() -> u8 { lib::part::get() }' > "$work/app.rt"

library_for --target x86_64-linux
program_for --target x86_64-linux
verdict
cp "$work/app.verdict" "$work/kept"

# No proof reads an interface that was made for another target.
step interface lib --target x86_64-windows "$work/lib.rt"
refused 'lib.interface was made for `x86_64-windows`, and this proof is about `x86_64-linux`' program_for

# A step that proves nothing still takes it.
step mir app --interface "$work/lib.interface" "$work/app.rt"

library_for
program_for
verdict
cmp "$work/app.verdict" "$work/kept"
