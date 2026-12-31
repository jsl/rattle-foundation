#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks `rattle contract-list` on a crate that has a function of every shape: its list is
# `contract_list/expected.jsonl`, line by line. Then what the list has to do beside that: its places cut out the text
# that they are of, it needs no right body, spec or proof, it follows a type to its real name, and it says what only
# the test build has.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
here=$(realpath -s "$(dirname "$0")")
library=$here/../../library
rm -rf "$1/contract_list"
mkdir -p "$1/contract_list/below"
cd "$1/contract_list"

crates=(core global os access heap alloc std)
list=$(IFS=,; echo "${crates[*]}")
declare -A below=([core]="" [global]="core" [os]="core" [access]="core os" [heap]="core access os" [alloc]="core global" \
    [std]="core access alloc global heap os")
all=()
for crate in "${crates[@]}"; do
    options=()
    for dependency in ${below[$crate]}; do
        options+=(--interface "below/$dependency.interface" --codegen-interface "below/$dependency.codegen-interface")
    done
    for step in interface codegen-interface; do
        "$rattle" $step --library-crates "$list" --crate-name "$crate" --output "below/$crate.$step" "${options[@]}" \
            "$library/$crate/src/lib.rt"
    done
    all+=(--interface "../below/$crate.interface" --codegen-interface "../below/$crate.codegen-interface")
done

# contracts FOLDER OUTPUT [OPTION...]. It runs in the folder, so that the files have the same names in each.
contracts() {
    (cd "$1" && timeout 60 "$rattle" contract-list --library-crates "$list" --crate-name one_of_each --output "../$2" \
        "${@:3}" "${all[@]}" src/lib.rt)
}

fail() {
    echo "$1"
    exit 1
}

# copy FOLDER: the crate again, for a change.
copy() {
    cp -rL "$here/contract_list" "$1"
    chmod -R u+w "$1"
}

copy whole
contracts whole list.jsonl
# Three kinds of line aren't in the expected list, since they have the checksums of the library's interfaces, belong with
# those, or have the hash of each file.
grep -v '^{"reason":"\(selection\|looked-at\|source\)"' list.jsonl > stable.jsonl
diff "$here/contract_list/expected.jsonl" stable.jsonl > difference || {
    cut -c1-400 difference
    fail "the list differs from contract_list/expected.jsonl; if that is meant, copy $PWD/stable.jsonl over it"
}

# The line of the selection has the same names as that of the crate, each interface in the order of the options, and
# nothing of a file's text. `looked-at` has what an edit can change without changing the crate.
part() {
    grep "^{\"reason\":\"$1\"" "$2"
}
selection=$(part selection list.jsonl)
[[ $(grep -c '^{"reason":"selection"' list.jsonl) == 1 && $(grep -c '^{"reason":"looked-at"' list.jsonl) == 1 ]]
crate_line=$(head -n 1 list.jsonl)
[[ $selection == '{"reason":"selection","version":1,'"$(sed -E 's/^.*("crate":"one_of_each",.*"cfg":\[.*\]),"marks":.*$/\1/' <<< "$crate_line")"',"files":'* ]] ||
    fail "the selection doesn't start as the line of the crate does"
files=$(sed -E 's/^.*"files":(\[.*\]),"included_files":.*$/\1/' <<< "$crate_line")
[[ $selection == *'"files":'"$files"',"left_out":[],"options":{"edition":2024,"env":[],"max_type_depth":128,'* ]] ||
    fail "the selection has other files than the line of the crate, or other options than were given"
[[ $(sed 's/^.*,"interfaces"://; s/,"codegen_interfaces":.*//' <<< "$selection" | grep -o '"crate":"[a-z]*","target"' | cut -d'"' -f4 | paste -sd' ') == \
    "${crates[*]}" ]] || fail "the selection's interfaces aren't those that were given, in their order"

copy commented
echo '// not a call: include_str!("nowhere.txt")' >> commented/src/marks.rt
contracts commented commented.jsonl
[[ $(part selection commented.jsonl) == "$selection" ]] || fail "a comment changed the selection"
part looked-at commented.jsonl | grep -q '"src/nowhere.txt"'

# Each file of the crate, and each that these include, has the SHA-256 of its bytes. An edit changes that of its file alone.
sources() {
    part source "$1" | sed -E 's/^.*"path":"([^"]*)","bytes":[0-9]*,"sha256":"([0-9a-f]*)"}$/\2  \1/'
}
(cd whole && sources ../list.jsonl | sha256sum --check --quiet --strict -) || fail "a line \`source\` has another hash than its file"
[[ $(part source list.jsonl | grep '"kind":"module"' | cut -d'"' -f14) == "$(grep -o '"path":"[^"]*"' <<< "$files" | cut -d'"' -f4)" ]] ||
    fail "the lines \`source\` of modules aren't the files of the line of the crate"
[[ $(diff <(sources list.jsonl) <(sources commented.jsonl) | grep '^>' | cut -c69-) == src/marks.rt ]] ||
    fail "a comment in one file changed other lines \`source\` than that file's"
for option in "--tests" "--edition one_of_each/2021" "--env one_of_each/A=secret" "--max-type-depth 100" "--target x86_64-windows"; do
    # shellcheck disable=SC2086 # an option and its value
    contracts whole other.jsonl $option
    [[ $(part selection other.jsonl) != "$selection" ]] || fail "the selection is the same with $option"
    ! part selection other.jsonl | grep -q secret || fail "the selection has the value of an \`--env\`"
done

# An `asm fn` says so, since the machine code that a proved program runs isn't in its body.
copy machine
cat >> machine/src/lib.rt << 'END'

asm fn doubled(number: u32) -> u32
    ensures { ⊤ }
    for "x86-64-v3" { specs.doubled }
{
    number.wrapping_mul(2)
}
END
contracts machine machine.jsonl
[[ $(grep '"asm":true' machine.jsonl | grep -o '"name":"[a-z_]*","path"') == '"name":"doubled","path"' ]] || fail "another function than the \`asm fn\` has \`asm\`"
! grep -q '"asm":true' list.jsonl || fail "a function that is no \`asm fn\` has \`asm\`"

# Every place of a clause starts at its keyword and ends after its brace, or is a macro's call.
count=0
while read -r kind file start end; do
    text=$(tail -c "+$((start + 1))" "whole/$file" | head -c "$((end - start))")
    [[ $text == "$kind"*"}" || $text == "limited!("*");" ]] || fail "a clause of $file isn't at $start: $text"
    count=$((count + 1))
done < <(grep -oP '"kind":"[a-z_]+","name":.*?"inherited":(true|false),"at":\{[^}]*\}' list.jsonl |
    sed -E 's/^"kind":"([a-z_]+)".*"file":"([^"]*)".*"byte_start":([0-9]+),"byte_end":([0-9]+)\}$/\1 \2 \3 \4/')
[[ $count -gt 30 ]] || fail "only $count clauses have a place"

# A body that doesn't type check, a contract that is false and specs that are gone change nothing but places after them
# and the file's own hash.
copy broken
rm -r broken/specs
echo 'fn wrong() -> u32 { true }' >> broken/src/marks.rt
contracts broken broken.jsonl
diff <(grep -v '::wrong"\|contracts-finished\|"reason":"source"' broken.jsonl) <(grep -v 'contracts-finished\|"reason":"source"' list.jsonl) ||
    fail "a wrong body or missing specs changed the list"
grep -q '"path":"one_of_each::marks::wrong"' broken.jsonl

# A header that names nothing is an error, and leaves no list.
echo 'fn worse(it: Missing) {}' >> broken/src/marks.rt
! contracts broken broken.jsonl 2> errors || fail "a header with an unknown type should be refused"
grep -q 'nothing named `Missing`' errors
[[ ! -e broken.jsonl ]]

# The compiler decides what a name means.
copy renamed
sed -i 's/^type u8 = u64;/type u8 = u16;/' renamed/src/lib.rt
contracts renamed renamed.jsonl
grep -q '"written":"u8","resolved":"u64"' list.jsonl
grep -q '"written":"u8","resolved":"u16"' renamed.jsonl
! grep -q '"resolved":"[^"]*u64' renamed.jsonl || fail "the old meaning of \`u8\` is still in the list"

# An interface that was made over another one for another target can have the contents of its honest twin. The file beside it
# says what it was made over, and its first line has the other target's name.
mkdir -p chain/{low,middle,high,top}/src
printf 'fn inside() -> u32 {\n    cfg!(windows) as u32 + cfg!(feature = "fast") as u32\n}\n\npub fn value() -> u32 {\n    inside()\n}\n' > chain/low/src/lib.rs
printf 'pub fn value() -> u32 {\n    low::value()\n}\n' > chain/middle/src/lib.rs
printf 'pub fn value() -> u32 {\n    middle::value()\n}\n' > chain/high/src/lib.rs
printf 'pub fn value() -> u32 {\n    high::value()\n}\n' > chain/top/src/lib.rs
# link STEP FOLDER CRATE BELOW [OPTION...]
link() {
    (cd "chain/$3" && "$rattle" "$1" --library-crates "$list" --crate-name "$3" --output "../../$2/$3.$1" "${@:5}" \
        "${all[@]/#..\/below/../../below}" ${4:+--interface "../../$2/$4.interface" --codegen-interface "../../$2/$4.codegen-interface"} src/lib.rs)
}
entry() {  # FOLDER KEY: a key of the entry for `high` in the list of `top`
    sed 's/,"codegen_interfaces":.*//' "$1/top.contract-list" | grep '"reason":"selection"' | grep -o '{"crate":"high".*' |
        grep -o "\"$2\":\(\"[0-9a-f]*\"\|\[[^]]*\]\)" | head -n 1
}
for folder in honest mixed fast; do
    mkdir $folder
    target=()
    [[ $folder != mixed ]] || target=(--target x86_64-windows)
    [[ $folder != fast ]] || target=(--feature low/fast --feature low/another)
    for step in interface codegen-interface; do link $step $folder low "" "${target[@]}"; done
    for step in interface codegen-interface; do link $step $folder middle low; done
    for step in interface codegen-interface; do link $step $folder high middle; done
    link contract-list $folder top high
done
[[ $(entry honest checksum) == "$(entry mixed checksum)" ]] || fail "the case has to be one that no checksum shows"
below() { grep "^{\"reason\":\"made-over\",\"version\":1,\"kind\":\"$2\",\"crate\":\"$3\"," "$1.made-over"; }  # FILE KIND CRATE
for kind in interface codegen-interface; do
    for folder in honest mixed; do
        file=$folder/middle.$kind
        [[ $(wc -l < $file.made-over) == $(($(grep -c '"made-over"' $file.made-over) + 1)) ]] || fail "$file.made-over isn't whole"
        tail -n 1 $file.made-over | grep -q '^{"reason":"made","version":1,"crate":"middle","target":"x86_64-linux","over":' || fail "$file.made-over isn't about \`middle\`"
    done
    below honest/middle.$kind $kind low | grep -q '"target":"x86_64-linux","over":null,"tests":false,' || fail "the honest $kind isn't listed"
    below mixed/middle.$kind $kind low | grep -q '"target":"x86_64-windows","over":"x86_64-linux","tests":false,' || fail "the $kind for Windows isn't listed"
done
sum='"[0-9a-f]{16}"'
tail -n 1 honest/middle.interface.made-over | grep -qE "\"interface\":$sum,\"codegen_interface\":null,\"lines\":[0-9]+,\"compiler\":\"[0-9a-f]+\"}\$" || fail "the list doesn't say what the step wrote"
# With another feature below, no first line and no checksum differs, so the files are the same ones. Only the list differs.
for kind in interface codegen-interface; do
    cmp -s honest/middle.$kind fast/middle.$kind || fail "the $kind changes with a file below it that has the same contents"
    ! cmp -s honest/middle.$kind.made-over fast/middle.$kind.made-over || fail "the list hides another feature below"
    below fast/middle.$kind $kind low | grep -qF '"feature=\"fast\""' || fail "the list doesn't name the feature below"
done
# Neither the order of two features nor that of two interfaces changes the list, nor the interface.
order() {  # FOLDER OPTION...
    mkdir "$1"
    "$rattle" interface --library-crates "$list" --crate-name order --output "$1/order.rti" --codegen-output "$1/order.rtc" \
        "${all[@]/#..\/below/below}" "${@:2}" chain/order.rs
}
printf 'pub fn value() -> u32 {\n    low::value()\n}\n' > chain/order.rs
files=() turned=()
for crate in low middle; do
    files+=(--interface honest/$crate.interface --codegen-interface honest/$crate.codegen-interface)
    turned=(--interface honest/$crate.interface --codegen-interface honest/$crate.codegen-interface "${turned[@]}")
done
order one --feature order/a --feature order/b "${files[@]}"
order features --feature order/b --feature order/a "${files[@]}"
order files --feature order/a --feature order/b "${turned[@]}"
tail -n 1 one/order.rti.made-over | grep -qE "\"interface\":$sum,\"codegen_interface\":$sum," || fail "the list lacks one of two files that the step wrote"
cmp one/order.rti.made-over features/order.rti.made-over || fail "the order of two features changes the list"
cmp one/order.rti.made-over files/order.rti.made-over || fail "the order of two interfaces changes the list"
cmp one/order.rti features/order.rti && cmp one/order.rtc features/order.rtc ||
    fail "the order of two features changes the interface"
# A step that fails leaves no older list.
mkdir failed
cp one/order.rti.made-over failed/order.rti.made-over
! "$rattle" interface --crate-name order --output failed/order.rti --interface missing.interface chain/order.rs 2> /dev/null
[[ ! -e failed/order.rti.made-over ]] || fail "a failed step left an older list"

# Its first line names another target that a file below it was made for, two crates down too. In `mixed`, `low` is for
# Windows over the library for Linux, and `middle` and `high` are for Linux.
name_of() { head -n 1 "$1" | cut -d' ' -f3-; }
for kind in interface codegen-interface; do
    [[ $(name_of honest/middle.$kind) == $kind && $(name_of honest/high.$kind) == $kind ]] || fail "an honest $kind names a target"
    [[ $(name_of mixed/low.$kind) == "$kind for x86_64-windows over x86_64-linux" ]] || fail "the $kind of \`low\` doesn't name Windows and Linux"
    for crate in middle high; do
        [[ $(name_of mixed/$crate.$kind) == "$kind for x86_64-linux over x86_64-windows" ]] || fail "the $kind of \`$crate\` doesn't say \`over\`"
    done
done
grep -q '{"crate":"high","target":"x86_64-linux","over":null,' honest/top.contract-list || fail "an honest \`high\` is over another target"
grep -q '{"crate":"high","target":"x86_64-linux","over":"x86_64-windows",' mixed/top.contract-list || fail "the list of \`top\` lacks \`over\`"
# Over two other targets it names one, whichever option came first.
printf 'pub fn value() -> u32 {\n    1\n}\n' > chain/web.rs
for step in interface codegen-interface; do
    "$rattle" $step --library-crates "$list" --crate-name web --target wasm64-unknown-unknown --output web.$step "${all[@]/#..\/below/below}" chain/web.rs
done
for order in "mixed/low web" "web mixed/low"; do
    options=()
    for file in $order; do options+=(--interface "$file.interface" --codegen-interface "$file.codegen-interface"); done
    "$rattle" interface --library-crates "$list" --crate-name both --output both.interface "${all[@]/#..\/below/below}" "${options[@]}" chain/web.rs
    [[ $(name_of both.interface) == "interface for x86_64-linux over x86_64-windows" ]] || fail "\`over\` depends on the order of the options: $order"
done

# With its tests, the list has two functions more, and says that only the tests have them.
contracts whole tests.jsonl --tests
! grep -q '"test_only":true' list.jsonl
diff <(grep '"reason":"function"' tests.jsonl | grep -v '"test_only":true') <(grep '"reason":"function"' list.jsonl)
[[ $(grep '"test_only":true' tests.jsonl | grep -o '"path":"[^"]*"' | tr '\n' ' ') == \
    '"path":"one_of_each::tests::helper" "path":"one_of_each::tests::midpoint_of_equal" ' ]]

# The conditions that the list says hold are those of `--print cfg` for the same options, whatever the target. Each
# does hold in a `.rs` file.
has_conditions() {
    local conditions
    contracts whole conditions.jsonl "$@"
    conditions=$("$rattle" --print cfg --crate-name one_of_each "$@" | sed 's/[\\"]/\\&/g; s/.*/"&"/' | paste -sd,)
    head -n 1 conditions.jsonl | grep -qF ",\"cfg\":[$conditions],\"marks\":" ||
        fail "\`cfg\` isn't what \`--print cfg\` lists for: $*"
}
targets=$("$rattle" --print target-list)
[[ -n $targets ]] || fail "\`--print target-list\` lists no target"
for target in $targets; do
    has_conditions --target "$target"
    # The list names its target. A second name for one target gives the list of the name that the list has.
    name=$(head -n 1 conditions.jsonl | sed -E 's/^.*"crate":"one_of_each","target":"([^"]*)".*$/\1/')
    contracts whole named.jsonl --target "$name" && cmp -s conditions.jsonl named.jsonl ||
        fail "the list for $target names \`$name\`, and the list for that is another"
    has_conditions --target "$target" --tests
    head -n 1 conditions.jsonl | grep -q '"cfg":\[[^]]*"test"[],]' || fail "\`cfg\` of a list with tests lacks \`test\`"
    has_conditions --target "$target" --no-debug-assertions one_of_each
    ! head -n 1 conditions.jsonl | grep -qF '"debug_assertions"' || fail "\`cfg\` has a condition that is off"
    has_conditions --target "$target" --feature one_of_each/fast --feature one_of_each/'a="b\c"'

    copy "for-$target"
    count=0
    while read -r condition; do
        count=$((count + 1))
        printf '#[cfg(%s)]\nfn on_%d() {}\n#[cfg(not(%s))]\nfn off_%d() {}\n' \
            "$condition" $count "$condition" $count >> "for-$target/src/dialect.rs"
    done < <("$rattle" --print cfg --target "$target")
    contracts "for-$target" each.jsonl --target "$target"
    [[ $count -gt 0 && $(grep -c '"name":"on_[0-9]*"' each.jsonl) == "$count" ]] ||
        fail "a condition of \`cfg\` doesn't hold for $target"
    ! grep -q '"name":"off_[0-9]*"' each.jsonl || fail "the opposite of a condition of \`cfg\` holds for $target"
done

# A target that there isn't gives an error, and leaves no list.
! contracts whole unknown.jsonl --target plan9 2> errors || fail "an unknown target should be refused"
grep -q 'unknown target `plan9`' errors
[[ ! -e unknown.jsonl ]] || fail "a refused target left a list"

contracts whole windows.jsonl --target x86_64-windows
head -n 1 windows.jsonl | grep -q '"target":"x86_64-windows"'
