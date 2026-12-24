#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Checks that a static links if it copies a pointer to a dependency's private function. It runs those
# programs, so it needs a sandbox.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/core")
mkdir -p "$1"
cd "$1"

# exits STATUS LIBRARY STATIC: `STATIC` is the program's pointer, which takes 1.
exits() {
    echo "$2" > lib.rt
    echo "static IT: [fn(u8) -> u8; 1] = [$3]; fn main() -> u8 { IT[0](1) }" > app.rt
    # `--unchecked`: with checks, a baseline build refuses the static of the first case, as a build of a `.rs` library
    # does (`lib::add` "has changed since a crate that uses it was compiled"). The private `const fn` that the constant
    # reaches has locations of its checks in its types, and the copy that the library exports for the call at compile
    # time has none, so their interfaces differ. `refused` below keeps that case, until it is mended.
    echo | "$rattle" build --unproved --unchecked --baseline --incremental --crate-name app --output app \
        "core=$core.rti" lib=lib.rt,core app=app.rt,core,lib > /dev/null
    ./app && status=0 || status=$?
    [[ $status == "$1" ]] || { echo "expected $1, and found $status, for: $2"; exit 1; }
}

exits 4 'const fn add(x: u8) -> u8 { x + 3 } pub const fn pointer() -> fn(u8) -> u8 { add }' 'lib::pointer()'
exits 6 'trait T { fn m(x: u8) -> u8 { x + 5 } } struct P; impl T for P {} pub const G: fn(u8) -> u8 = P::m;' lib::G
exits 8 'trait T { fn m(x: u8) -> u8; } struct P; impl T for P { fn m(x: u8) -> u8 { x + 7 } }
    pub const G: fn(u8) -> u8 = <P as T>::m;' lib::G

# The refusal that `--unchecked` avoids above: the message names the way out. When a build accepts this, take `--unchecked`
# out of `exits` and this case with it.
refused() {
    echo 'const fn add(x: u8) -> u8 { x + 3 } pub const fn pointer() -> fn(u8) -> u8 { add }' > lib.rt
    echo 'static IT: [fn(u8) -> u8; 1] = [lib::pointer()]; fn main() -> u8 { IT[0](1) }' > app.rt
    if echo | "$rattle" build --unproved --baseline --incremental --crate-name app --output refused \
        "core=$core.rti" lib=lib.rt,core app=app.rt,core,lib > /dev/null 2> errors; then
        echo "the build accepts the static that it refused: take --unchecked out of exits"
        exit 1
    fi
    grep -q 'has changed since a crate that uses it was compiled; if it is a private `const fn`' errors &&
        grep -q 'make it `pub` or build with `--unchecked`' errors || { echo "the refusal says something else:"; cat errors; exit 1; }
}
refused
