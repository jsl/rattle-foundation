// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `{:?}` of a `PhantomData<T>` is only its name. rustc writes `T`'s name after it, as in `PhantomData<u8>`.

use std::marker::PhantomData;

#[derive(Debug)]
struct Id<T> {
    number: u32,
    kind: PhantomData<T>,
}

fn main() {
    println!("{:?}", PhantomData::<u8>);
    println!("{:?}", Id::<String> { number: 7, kind: PhantomData });
}
