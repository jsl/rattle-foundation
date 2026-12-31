#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# A crate's proof is about the target that its source was chosen for. No step may join it to a proof about another.
source "$(dirname "$0")/steps.sh"
library=core
web=(--target wasm64-unknown-unknown)

prove() {
  step "$@" "${logic[@]}" --checked-logic "$work/core.logic"
}

# refused TEXT COMMAND...
refused() {
  fails "${@:2}" && grep -qF "$1" "$work/errors" ||
    { echo "expected an error with: $1"; cat "$work/errors"; exit 1; }
}

# The library's files for one target. Each proof is made with `--untracked`, as `cargo rattle prove` and Bazel make theirs: a
# tracked step refuses most of the mixes below already, since it finds that a file has changed. The names have to refuse them.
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

# Each target has its own file of `part`.
echo 'pub mod part;' > "$work/lib.rt"
echo 'pub fn get() -> u8 { 7 }' > "$work/part.rt"
echo 'pub fn get() -> u8 { let it = 8; it }' > "$work/part.wasm.rt"
echo 'fn main() -> u8 { lib::part::get() }' > "$work/app.rt"

library_for --target x86_64-linux
program_for --target x86_64-linux
verdict
cp "$work/app.verdict" "$work/kept"

# A verdict is about Linux.
library_for "${web[@]}"
refused 'lib.theorem is the theorem of a source chosen for `wasm64-unknown-unknown`, and a verdict is about `x86_64-linux`' verdict
[[ ! -e $work/app.verdict ]]
library_for
verdict
cmp "$work/app.verdict" "$work/kept"

# One for the Web is about the Web, and it is about MIR alone.
refused 'lib.theorem is the theorem of a source chosen for `x86_64-linux`, and a verdict is about `wasm64-unknown-unknown`' \
  prove verdict app "${web[@]}" "$work/lib.theorem" "$work/app.theorem"
# A refusal leaves no older file that could be taken for its answer.
echo old | tee "$work/list" > "$work/app.verdict"
refused 'a verdict about MIR alone keeps no MIR, so it takes no `--hash-output`' \
  prove verdict app "${web[@]}" --hash-output "$work/list" "$work/lib.theorem" "$work/app.theorem"
[[ ! -e $work/list && ! -e $work/app.verdict ]]
# A step that writes no theorem has none that a list could be about, and one of a crate without tests writes an empty one.
echo old | tee "$work/list" > "$work/app.theorem"
refused 'a trial writes no theorem that a list could be about, so it takes no `--hash-output`' \
  prove theorem app --untracked --trial --hash-output "$work/list" "$work/app.rt"
[[ ! -e $work/list && ! -e $work/app.theorem ]]
prove theorem app --untracked --tests --hash-output "$work/list" --interface "$work/lib.interface" "$work/app.rt"
[[ -e $work/app.theorem && ! -s $work/app.theorem ]]
[[ $(wc -l < "$work/list") == 1 && $(< "$work/list") == '{"reason":"theorem","version":1,"crate":"app","lines":0,'* ]]

# Nobody has agreed to the Web target, and nothing here writes a module for it.
"$RATTLE" --help > "$work/help"
[[ $(grep -c 'draft' "$work/help") -ge 4 ]]
! grep -q 'build_wasm' "$work/help"
refused 'no other program here does' "$RATTLE" build "${web[@]}" --unproved --crate-name app --output "$work/module" "app=$work/app.rt"

# The facts of the host that a crate asks for are a set, and each crate has one.
refused '`--asks app=3,0,3` names the fact `3` more than once' prove host-facts app "${web[@]}" --asks app=3,0,3 "$work/app.theorem"
refused '`app` has more than one `--asks`' prove host-facts app "${web[@]}" --asks app=0 --asks lib=0 --asks app=0 "$work/app.theorem"

# No proof reads an interface that was made for another target, in either direction.
for made_for in x86_64-windows wasm64-unknown-unknown; do
  step interface lib --target $made_for "$work/lib.rt"
  refused "lib.interface was made for \`$made_for\`, and this proof is about \`x86_64-linux\`" program_for
  # Nor to find out whether there is anything to prove, though the step would then write an empty file.
  refused "lib.interface was made for \`$made_for\`, and this proof is about \`x86_64-linux\`" \
    prove theorem app --untracked --if-io-tests "$work/lib.interface" "$work/app.rt"
done

# A step that proves nothing still takes it.
step mir app --interface "$work/lib.interface" "$work/app.rt"

library_for "${web[@]}"
program_for "${web[@]}"
step interface lib "$work/lib.rt"
refused 'lib.interface was made for `x86_64-linux`, and this proof is about `wasm64-unknown-unknown`' program_for "${web[@]}"
library_for
program_for
verdict
cmp "$work/app.verdict" "$work/kept"

# Nor does it read such contracts, or a file beside them. The interfaces alone wouldn't show it: `app` would be proved from a
# promise that its own target's `lib` doesn't make.
library_for "${web[@]}"
mkdir "$work/web"
cp "$work"/lib.contracts{,.below,.layouts} "$work/web"
step interface lib "$work/lib.rt"
refused 'lib.contracts was made for `wasm64-unknown-unknown`, and this proof is about `x86_64-linux`' program_for
# Linux's contracts again. The files beside them are swapped in one by one.
prove contracts lib --untracked "$work/lib.rt"
program_for
cp "$work/lib.contracts.below" "$work/kept.below"
cp "$work/web/lib.contracts.below" "$work"
refused 'lib.contracts.below was made for `wasm64-unknown-unknown`' program_for
cp "$work/kept.below" "$work/lib.contracts.below"
program_for
prove typing app --contracts "$work/lib.contracts" "$work/app.theorem"
cp "$work/web/lib.contracts.layouts" "$work"
refused 'lib.contracts.layouts was made for `wasm64-unknown-unknown`' \
  prove typing app --contracts "$work/lib.contracts" "$work/app.theorem"

# An interface also names another target that one below it was made for, however far below. `low`, `mid`, `high` and `top` are
# for Linux here. Only the interface of `low` that `mid` was made over is for another target, so `mid::V` is that target's.
echo 'mod value; pub const V: u32 = value::V;' > "$work/low.rt"
echo 'pub const V: u32 = 5;' > "$work/value.rt"
echo 'pub const V: u32 = 700;' > "$work/value.windows.rt"
echo 'pub const V: u32 = 900;' > "$work/value.wasm.rt"
echo 'pub const V: u32 = low::V;' > "$work/mid.rt"
echo 'pub const V: u32 = mid::V;' > "$work/high.rt"
cat > "$work/Lib.antt" << 'END'
from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where
from Rattle.top.crate.needs use main-returns-goal
pub main-returns {𝓁} : main-returns-goal {𝓁}
main-returns known = grind_qf
END

# given CRATE...: the options that give a step these crates below its own.
given() {
  interfaces=() promises=()
  for below in "$@"; do
    interfaces+=(--interface "$work/$below.interface")
    promises+=(--contracts "$work/$below.contracts")
  done
}

# interface_of CRATE BELOW...
interface_of() {
  given "${@:2}"
  step interface "$1" "${interfaces[@]}" "$work/$1.rt"
}

# proofs_of CRATE BELOW...
proofs_of() {
  given "${@:2}"
  prove contracts "$1" --untracked "${interfaces[@]}" "${promises[@]}" "$work/$1.rt"
  prove theorem "$1" --untracked "${interfaces[@]}" "${promises[@]}" --contracts "$work/$1.contracts" "$work/$1.rt"
}

# top STEP VALUE BELOW...: a step of a program that claims that the constant of the last crate below is VALUE.
top() {
  printf 'fn main() -> u8\n    ensures { result ≡ 1 }\n{\n    if %s::V == %s { 1 } else { 0 }\n}\n' "${@: -1}" "$2" > "$work/top.rt"
  given "${@:3}"
  local proofs=()
  [[ $1 == contracts ]] || proofs=(--antt "Lib.antt=$work/Lib.antt")
  prove "$1" top --untracked "${interfaces[@]}" "${promises[@]}" "${proofs[@]}" "$work/top.rt"
}

honest() {
  interface_of low
  interface_of mid low
  interface_of high low mid
}

honest
proofs_of low
proofs_of mid low
proofs_of high low mid
for crates in "low mid" "low mid high"; do
  read -ra crates <<< "$crates"
  top theorem 5 "${crates[@]}"
  prove verdict top --fuel 0 --no-fallback $(printf "$work/%s.theorem " "${crates[@]}") "$work/top.theorem"
  status=0
  "$work/top.verdict" || status=$?
  [[ $status == 1 ]]
  fails top theorem 700 "${crates[@]}"
done

for other in x86_64-windows:700 wasm64-unknown-unknown:900; do
  target=${other%:*} value=${other#*:}
  over="was made for \`x86_64-linux\` over an interface for \`$target\`, and this proof is about \`x86_64-linux\` alone"
  step interface low --target "$target" "$work/low.rt"
  interface_of mid low
  interface_of low
  for step in contracts theorem; do
    refused "mid.interface $over" top $step "$value" low mid
    [[ ! -e $work/top.$step ]]
  done
  refused "mid.interface $over" prove theorem top --untracked --if-io-tests "$work/mid.interface" "$work/top.rt"
  # A step that proves nothing takes it, and passes the word on. Then `mid` is Linux's again, and `high` isn't.
  interface_of high low mid
  interface_of mid low
  for step in contracts theorem; do
    refused "high.interface $over" top $step "$value" low mid high
  done
  honest
  top theorem 5 low mid high
done
