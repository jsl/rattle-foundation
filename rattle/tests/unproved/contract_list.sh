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
diff "$here/contract_list/expected.jsonl" list.jsonl > difference || {
    cut -c1-400 difference
    fail "the list differs from contract_list/expected.jsonl; if that is meant, copy $PWD/list.jsonl over it"
}

# Every place of a clause starts at its keyword and ends after its brace, or is a macro's call.
count=0
while read -r kind file start end; do
    text=$(tail -c "+$((start + 1))" "whole/$file" | head -c "$((end - start))")
    [[ $text == "$kind"*"}" || $text == "limited!("*");" ]] || fail "a clause of $file isn't at $start: $text"
    count=$((count + 1))
done < <(grep -oP '"kind":"[a-z_]+","name":.*?"inherited":(true|false),"at":\{[^}]*\}' list.jsonl |
    sed -E 's/^"kind":"([a-z_]+)".*"file":"([^"]*)".*"byte_start":([0-9]+),"byte_end":([0-9]+)\}$/\1 \2 \3 \4/')
[[ $count -gt 30 ]] || fail "only $count clauses have a place"

# Changing the spacing of an attribute must not put it in the function's header.
copy spaced
cat >> spaced/src/marks.rt <<'END'
# /* not the bracket: [ */ [inline]
# // the next attribute
[total]
pub fn marked(n: u8) -> u8 { n }
END
contracts spaced spaced.jsonl
grep -F '"header":"pub fn marked(n: u8) -> u8"' spaced.jsonl | grep -qF '"marks":["total"]'

# A body that doesn't type check, a contract that is false and specs that are gone change nothing but places after them.
copy broken
rm -r broken/specs
echo 'fn wrong() -> u32 { true }' >> broken/src/marks.rt
contracts broken broken.jsonl
diff <(grep -v '::wrong"\|contracts-finished' broken.jsonl) <(grep -v contracts-finished list.jsonl) ||
    fail "a wrong body or missing specs changed the list"
grep -q '"path":"one_of_each::marks::wrong"' broken.jsonl

# A header that names nothing is an error, and leaves no list.
echo 'fn worse(it: Missing) {}' >> broken/src/marks.rt
! contracts broken broken.jsonl 2> errors || fail "a header with an unknown type should be refused"
grep -q 'nothing named `Missing`' errors
[[ ! -e broken.jsonl ]]

# Equal resolved types can give different lifetimes to a result. The body is deliberately no clue.
copy loans
cat >> loans/src/marks.rt <<'END'
type Bytes<'a> = &'a [u16];
pub fn left<'a, 'b>(x: Bytes<'a>, y: Bytes<'b>) -> Bytes<'a> { missing() }
pub fn right<'a, 'b>(x: Bytes<'a>, y: Bytes<'b>) -> Bytes<'b> { missing() }
pub fn both<'a>(x: &'a u16, y: &'a u16) -> &'a u16 { x }
pub fn shorten<'a, 'b: 'a>(x: &'b str) -> &'a str { x }
pub fn keep(f: fn(&u16) -> &u16, x: &mut u16) -> &mut u16 { x }
pub fn wrap(x: &u16) -> Option<&u16> { Some(x) }
pub fn pinned<'a>(x: &'a pin const u16) -> &'a pin const u16 { x }
pub fn slices<'a, 'b>(x: &'a pin const [u16], y: &'b pin mut [u16]) -> &'b pin mut [u16] { y }
pub fn shared_slice(x: &pin const [u16]) -> &pin const [u16] { x }
pub fn forever<'a>(x: &'a u16, y: &'static u16) -> &'static u16 { y }
pub struct Row(u16);
impl Row {
    pub fn item(&self, y: &u16) -> &u16 { &self.0 }
}
END
contracts loans loans.jsonl
loan() {
    grep -F "\"path\":\"one_of_each::marks::$1\"" loans.jsonl | grep -qF "\"borrow_lifetimes\":{$2}"
}
loan left '"parameters":[0,1],"result":0,"outlives":[]'
loan right '"parameters":[0,1],"result":1,"outlives":[]'
loan both '"parameters":[0,0],"result":0,"outlives":[]'
loan shorten '"parameters":[1],"result":0,"outlives":[{"longer":1,"shorter":0}]'
loan forever '"parameters":[0,"static"],"result":"static","outlives":[]'
loan keep '"parameters":[null,0],"result":0,"outlives":[]'
loan impl-Row::item '"parameters":[0,1],"result":0,"outlives":[]'
loan pinned '"parameters":[0],"result":0,"outlives":[]'
loan slices '"parameters":[0,1],"result":1,"outlives":[]'
loan shared_slice '"parameters":[0],"result":0,"outlives":[]'
wrap=$(grep -F '"path":"one_of_each::marks::wrap"' loans.jsonl)
[[ $wrap != *$'\n'* && $wrap != *'"borrow_lifetimes"'* ]] ||
    fail "expected one wrap without an outer borrow"
# The compiler decides what a name means.
copy renamed
sed -i 's/^type u8 = u64;/type u8 = u16;/' renamed/src/lib.rt
contracts renamed renamed.jsonl
grep -q '"written":"u8","resolved":"u64"' list.jsonl
grep -q '"written":"u8","resolved":"u16"' renamed.jsonl
! grep -q '"resolved":"[^"]*u64' renamed.jsonl || fail "the old meaning of \`u8\` is still in the list"

# A name in a sibling module, or later in the file, cannot hide a read. Local calls do not count.
mkdir -p shadow/src
cat > shadow/src/lib.rt <<'END'
mod child;
fn before() -> &'static str { file!() }
macro_rules! file { () => { "local" } }
fn after() -> &'static str { file!() }
fn qualified() -> &'static str { core::file!() }
mod inner {
    macro_rules! line { () => { 0 } }
    fn local() -> u32 { line!() }
}
macro_rules! number { () => { line!() } }
fn outside() -> u32 { line!() }
mod writer {
    macro_rules! line { () => { 0 } }
    #[macro_export]
    macro_rules! at_call { () => { line!() } }
}
fn elsewhere() -> u32 { crate::at_call!() }
END
echo 'fn earlier() -> u32 { line!() }' > shadow/src/child.rt
contracts shadow shadow.jsonl
diff -u <(printf '%s\n' 'file null 2' 'file null 5' 'line "number" 10' 'line null 11' 'line "at_call" 15' 'line null 1') \
    <(grep -oP '"macro":"\w+","text":"[^"]*","in_rules_of":[^,]+,"at":\{[^}]*\}' shadow.jsonl |
      sed -E 's/^"macro":"([^"]+)".*"in_rules_of":([^,]+),.*"line":([0-9]+),.*/\1 \2 \3/')

# A leading :: starts a path even after a keyword. The crate alias points to our own macro.
mkdir -p rooted/src
cat > rooted/src/lib.rt <<'END'
extern crate self as me;
#[macro_export]
macro_rules! file { () => { "local" } }
fn local() -> &'static str { return ::me::file!(); }
fn builtin() -> &'static str { return ::core::file!(); }
END
contracts rooted rooted.jsonl
[[ $(grep -o '"macro":"file"' rooted.jsonl | wc -l) == 1 ]]
grep -qF '"text":"file!()","in_rules_of":null,"at":{"file":"src/lib.rt","line":5,"column":47,' rooted.jsonl

# With its tests, the list has two functions more, and says that only the tests have them.
contracts whole tests.jsonl --tests
! grep -q '"test_only":true' list.jsonl
diff <(grep '"reason":"function"' tests.jsonl | grep -v '"test_only":true') <(grep '"reason":"function"' list.jsonl)
[[ $(grep '"test_only":true' tests.jsonl | grep -o '"path":"[^"]*"' | tr '\n' ' ') == \
    '"path":"one_of_each::tests::helper" "path":"one_of_each::tests::midpoint_of_equal" ' ]]

contracts whole windows.jsonl --target x86_64-windows
head -n 1 windows.jsonl | grep -q '"target":"x86_64-windows"'
