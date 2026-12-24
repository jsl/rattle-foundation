// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! A number that a row states for a `u32` field is refused when it is past `u32::MAX`, not kept
//! to its low 32 bits: a sort of 2^32 must not read as sort 0. A fixity is what `Fixity::json`
//! writes — `null`, or one of `left`, `right`, `non` and a level.

use antt_formats::rows::{Assoc, Declared, Derived, Fixity, Global, Interface};
use serde_json::{Value, json};

/// The least number past `u32::MAX`.
const PAST: u64 = u32::MAX as u64 + 1;

/// A `Global` row with nothing in its lists: `kernel` says what the row stands for.
fn global(kernel: Value) -> Value {
    json!({
        "name": "g",
        "kernel": kernel,
        "set": [],
        "axiom": false,
        "levels": [],
        "telescope": [],
        "determined": [],
        "module": [],
        "unfoldable": false,
        "private": false,
        "pattern": false,
    })
}

/// A `Derived` row: a sort, and the constructors that `ap` and `tails` speak of.
fn derived(sort: u64, ap: Value, tails: Value) -> Value {
    json!({
        "data": "D",
        "sort": sort,
        "ap": ap,
        "tails": tails,
        "levels": [],
        "kappa": "k",
    })
}

#[test]
fn fixity_level_past_u32_is_refused() {
    assert!(Fixity::of_json(&json!(["left", PAST])).is_err());
    assert_eq!(
        Fixity::of_json(&json!(["left", u32::MAX]))
            .unwrap()
            .unwrap()
            .level,
        u32::MAX
    );
}

#[test]
fn fixity_words_and_forms_from_outside_are_refused() {
    assert!(Fixity::of_json(&json!(["sideways", 3])).is_err());
    assert!(Fixity::of_json(&json!("left")).is_err());
    assert!(Fixity::of_json(&json!(["left"])).is_err());
    assert_eq!(Fixity::of_json(&json!(null)).unwrap(), None);
    assert_eq!(
        Fixity::of_json(&json!(["non", 3])).unwrap().unwrap().assoc,
        Assoc::Non
    );
}

#[test]
fn field_index_past_u32_is_refused() {
    let kind = json!({"field": 0, "index": PAST, "fixity": null, "pub": true});
    let row = json!({"name": "f", "kind": kind});
    assert!(Declared::of_json(&row).is_err());
}

#[test]
fn stands_for_numbers_past_u32_are_refused() {
    assert!(Global::of_json(&global(json!({"sort": PAST, "data": "D"}))).is_err());
    assert!(Global::of_json(&global(json!({"con": PAST, "data": "D"}))).is_err());
    assert!(Global::of_json(&global(json!({"def": "x"}))).is_ok());
}

#[test]
fn module_block_numbers_past_u32_are_refused() {
    let mut row = global(json!({"def": "x"}));
    row["module"] = json!([[PAST, 0, 0]]);
    assert!(Global::of_json(&row).is_err());
}

#[test]
fn derived_sort_past_u32_is_refused() {
    assert!(Derived::of_json(&derived(PAST, json!([]), json!([]))).is_err());
}

#[test]
fn derived_constructor_numbers_past_u32_are_refused() {
    assert!(Derived::of_json(&derived(0, json!([[PAST, "c"]]), json!([]))).is_err());
    assert!(Derived::of_json(&derived(0, json!([]), json!([[PAST, []]]))).is_err());
    assert!(Derived::of_json(&derived(0, json!([[0, "c"]]), json!([[0, []]]))).is_ok());
}

#[test]
fn interface_takes_past_u32_is_refused() {
    let iface = json!({
        "globals": [],
        "exports": [],
        "uses": [],
        "modules": [],
        "derived": [],
        "takes": PAST,
    });
    assert!(Interface::of_json(&iface).is_err());
}

#[test]
fn an_ordinary_interface_still_reads() {
    let iface = json!({
        "globals": [],
        "exports": [],
        "uses": [],
        "modules": [],
        "derived": [derived(1, json!([[0, "c"]]), json!([]))],
    });
    let read = Interface::of_json(&iface).unwrap();
    assert_eq!(read.takes, 0);
    assert_eq!(read.derived.len(), 1);
}
