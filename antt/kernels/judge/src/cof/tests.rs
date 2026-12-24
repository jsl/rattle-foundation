// Copyright 2026 The Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `equivalent` against the two implications, which it was before it looked at operands.

use super::*;
use crate::globals::{Decl, Globals, Item, Mentions, Symbol};
use crate::held::install_symbol;
use crate::limit::Meter;
use crate::machine::Memory;
use crate::reads::Noted;
use crate::term::{Node, Pen};
use std::sync::atomic::AtomicU32;

/// SplitMix64, below `n`.
fn below(seed: &mut u64, n: usize) -> usize {
    *seed = seed.wrapping_add(0x9e37_79b9_7f4a_7c15);
    let z = (*seed ^ (*seed >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    let z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    ((z ^ (z >> 31)) % n as u64) as usize
}

#[derive(Clone, PartialEq)]
enum Form {
    /// ⊤, ⊥, a variable or a symbol
    Imm(Val),
    Eq(Val, Val),
    /// a conjunction, or else a disjunction
    Of(bool, Box<Form>, Box<Form>),
}

fn of(and: bool, a: Form, b: Form) -> Form {
    Form::Of(and, a.into(), b.into())
}

fn leaf(seed: &mut u64, symbols: &[Val]) -> Form {
    // (atoms with a bit of their own and atoms that share one; of 𝔽 from `EXACT` on the odd, of 𝕀 the even)
    let dims = [0, 1, 2, EXACT, EXACT + 2].map(Val::dim);
    let ends = [Val::ZERO, Val::ONE];
    let vars = [3, EXACT + 1].map(|x| Val::imm(Imm::CofVar, x));
    match below(seed, 16) {
        0 => Form::Imm([Val::TOP, Val::BOT][below(seed, 2)]),
        1 | 2 => Form::Imm(vars[below(seed, 2)]),
        3 | 4 if !symbols.is_empty() => Form::Imm(symbols[below(seed, symbols.len())]),
        5 => Form::Eq(dims[below(seed, 5)], dims[below(seed, 5)]),
        _ => Form::Eq(dims[below(seed, 5)], ends[below(seed, 2)]),
    }
}

fn form(seed: &mut u64, depth: usize, symbols: &[Val]) -> Form {
    if depth == 0 || below(seed, 4) == 0 {
        return leaf(seed, symbols);
    }
    let a = form(seed, depth - 1, symbols);
    let b = form(seed, depth - 1, symbols);
    of(below(seed, 2) == 0, a, b)
}

fn operands(f: &Form, and: bool, all: &mut Vec<Form>) {
    match f {
        Form::Of(it, a, b) if *it == and => {
            operands(a, and, all);
            operands(b, and, all);
        }
        _ => all.push(f.clone()),
    }
}

/// A tree of one connective over these, in this order, grouped at random.
fn grouped(seed: &mut u64, and: bool, all: &[Form]) -> Form {
    if let [one] = all {
        return one.clone();
    }
    let at = 1 + below(seed, all.len() - 1);
    let a = grouped(seed, and, &all[..at]);
    let b = grouped(seed, and, &all[at..]);
    of(and, a, b)
}

/// The operands in another order and grouping, some twice. `deep`: those inside them too.
fn reordered(seed: &mut u64, and: bool, mut all: Vec<Form>, deep: bool) -> Form {
    for f in &mut all {
        if let Form::Of(it, ..) = *f
            && deep
        {
            let mut inner = Vec::new();
            operands(f, it, &mut inner);
            *f = reordered(seed, it, inner, deep);
        }
    }
    for _ in 0..below(seed, 3) {
        all.push(all[below(seed, all.len())].clone());
    }
    for k in (1..all.len()).rev() {
        all.swap(k, below(seed, k + 1));
    }
    grouped(seed, and, &all)
}

fn made(m: &mut Machine, f: &Form) -> Val {
    match *f {
        Form::Imm(v) => v,
        Form::Eq(r, s) => m.cof_eq(r, s),
        Form::Of(and, ref a, ref b) => {
            let [a, b] = [a, b].map(|f| made(m, f));
            if and { m.cof_and(a, b) } else { m.cof_or(a, b) }
        }
    }
}

struct Said {
    holds: bool,
    work: u64,
    reads: Noted,
}

/// In a task of its own, so that neither way finds what the other kept.
fn said(m: &mut Machine, [a, b]: [&Form; 2], allowance: Option<u32>, old: bool) -> Said {
    m.begin(u64::MAX, u64::MAX, 0);
    let [a, b] = [a, b].map(|f| made(m, f));
    if let Some(left) = allowance {
        m.conv.cof_factor_probe_left = left;
    }
    let before = m.meter.spent();
    let holds = match old {
        true => m.entails(a, b) && m.entails(b, a),
        false => m.equivalent(a, b),
    };
    Said {
        holds,
        work: m.meter.spent() - before,
        reads: m.reads.noted(),
    }
}

/// The same answer and reads; and the same work, or a yes for none. Whether it was such a yes.
fn agree(m: &mut Machine, pair: [&Form; 2], allowance: Option<u32>) -> (bool, bool) {
    let new = said(m, pair, allowance, false);
    let old = said(m, pair, None, true);
    assert_eq!(new.holds, old.holds);
    assert_eq!(new.reads, old.reads);
    let spared = new.holds && new.work == 0 && old.work > 0;
    assert!(spared || new.work == old.work);
    (new.holds, spared)
}

fn symbols(g: &Globals) -> [Val; 2] {
    [0, 1].map(|outer| {
        let id = g.new_id();
        let bound = g.terms.build(&mut Pen::default()).mk(Node::Top);
        let (rank, derived) = Default::default();
        let symbol = Symbol {
            bound,
            rank,
            derived,
        };
        install_symbol(g, &mut Meter::default(), &symbol).expect("a symbol");
        g.put(
            id,
            Item {
                outer: AtomicU32::new(outer),
                mentions: Mentions::new(&[], &[], false),
                flags: crate::term::SYM,
                decl: Decl::Symbol(symbol),
            },
        );
        Val::imm(Imm::Symbol, id.0)
    })
}

/// Pairs that are reordered, reordered and then changed, or drawn apart. With how many held, did not, and were spared.
fn compare(seed: u64, cases: usize, with_symbols: bool) -> [usize; 3] {
    let (g, memory) = (Globals::new(1 << 20), Memory::new(1 << 22).expect("room"));
    let symbols = symbols(&g);
    let symbols = if with_symbols { &symbols[..] } else { &[] };
    let (mut m, mut seed) = (Machine::new(&g, &memory), seed);
    let mut counts = [0; 3];
    for case in 0..cases {
        let and = below(&mut seed, 2) == 0;
        let many = 2 + below(&mut seed, 5);
        let mut all = Vec::from_iter((0..many).map(|_| form(&mut seed, 2, symbols)));
        let a = grouped(&mut seed, and, &all);
        let mut other = and;
        match case % 8 {
            0..=2 => {}
            3 => _ = all.remove(below(&mut seed, all.len())),
            4 => all.push(leaf(&mut seed, symbols)),
            5 => {
                let at = below(&mut seed, all.len());
                all[at] = form(&mut seed, 2, symbols);
            }
            6 => other = !and,
            _ => all = vec![form(&mut seed, 4, symbols)],
        }
        let b = reordered(&mut seed, other, all, case % 8 == 2);
        for pair in [[&a, &b], [&b, &a]] {
            let (holds, spared) = agree(&mut m, pair, None);
            counts[usize::from(!holds)] += 1;
            counts[2] += usize::from(spared);
            let few = below(&mut seed, 24) as u32;
            assert_eq!(agree(&mut m, pair, Some(few)).0, holds);
        }
    }
    counts
}

#[test]
fn equivalence_is_the_two_implications() {
    let [yes, no, spared] = compare(1, 6000, false);
    assert!(yes > 3000 && no > 1000, "{yes} {no}");
    assert!(cfg!(antt_plain_way) || spared > 2000, "{spared}");
}

#[test]
fn with_symbols_the_reads_are_those_of_the_two_implications() {
    let [yes, no, spared] = compare(2, 3000, true);
    assert!(yes > 1500 && no > 500, "{yes} {no}");
    // (some pairs name no symbol)
    assert!(cfg!(antt_plain_way) || spared > 0);
}

/// Forty two-way disjunctions have 2⁴⁰ clauses, more than the implications may make.
#[test]
#[cfg(not(antt_plain_way))]
fn many_reordered_factors_are_not_multiplied_out() {
    let (g, memory) = (Globals::new(1 << 16), Memory::new(1 << 22).expect("room"));
    let mut m = Machine::new(&g, &memory);
    let dim = |x, end| Form::Eq(Val::dim(x), end);
    let mut all =
        Vec::from_iter((0..40).map(|x| of(false, dim(2 * x, Val::ZERO), dim(2 * x, Val::ONE))));
    let mut seed = 3;
    let a = grouped(&mut seed, true, &all);
    all.reverse();
    let b = grouped(&mut seed, true, &all);
    let new = said(&mut m, [&a, &b], None, false);
    assert!(new.holds && new.work == 0);
}
