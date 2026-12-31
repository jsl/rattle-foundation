# Copyright 2026 Open Rattle contributors
# Modified by the Rattle Foundation contributors, 2026.
# SPDX-License-Identifier: Apache-2.0
"""Tests of library.py: python3 -B tools/contracts/test_library.py"""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import library  # noqa: E402

CORE = """
//! pub fn in_a_comment() -> u8 { 1 }
pub mod iter;
pub mod list;
mod hidden;
mod private;
pub mod intrinsics;
pub mod lang;
mod macros;
pub use hidden::shown;
pub use private::{Named, inner as renamed};

pub mod prelude {
    pub use crate::iter::Iterator;
}
"""

ITER = """
pub trait Iterator<level l> logic l {
    type Item;
    ghost next_gives: { Self → Option Self-Item → Self → Type l } = { λ _ _ _. Unit {l} };
    ghost laws: { Self → Type 0 };

    fn next(&mut self) -> Option<Self::Item>
        ensures { next_gives self.old result self.new };
    fn size_hint(&self) -> (usize, Option<usize>) { (0, None) }
    final fn by_ref(&mut self) -> &mut Self ensures { result ≡ self } { self }
}

pub struct Said<T> { item: T }
pub struct Silent<T>(T);

impl<T: Copy> Iterator for Said<T> {
    type Item = T;
    ghost next_gives = { specs.iter.Gives };
    fn next(&mut self) -> Option<T> total_if { ⊤ } { None }
}
impl<T, F: Fn(u8) -> T> Iterator for Silent<T> where T: Copy {
    type Item = T;
    fn next(&mut self) -> Option<T> { let _ = "fn in_a_string() -> u8 {"; fn in_a_body() -> u8 { 1 } None }
}
impl<T> Drop for Silent<T> { fn drop(&mut self) {} }
"""

LIST = """
use super::private::Secret;
pub struct List<T> { items: T }
struct Own;

impl<T: Drop> List<T> {
    pub const fn len(&self) -> usize ensures { result ≡ length self.now } { 0 }
    pub fn old_only(&mut self) -> usize
        requires { 0 < length self.old }
        ensures same { length self.old ≡ 1 }
    { 0 }
    pub fn both(&mut self, other: &mut List<T>, by: &'a mut u8) -> (u8, u8)
        where T: Copy,
        total_if { ⊤ }
        ensures { result.0 ≡ 1 × self.new ≡ self.old }
        ensures kept { other.new ≡ other.old }
    { (1, 1) }
    pub fn under_a_binder(self) -> u8 ensures { $at usize_bits λ bits _. result ≡ specs.int.wrapped bits self } { 1 }
    pub fn a_field(self) -> u8 ensures { self.result ≡ 1 } { 1 }
    pub fn raw(&self) -> *const T ghost m: { specs.Model } ensures* { specs.fact (result-model ≡ m) } { x }
    pub fn rows(self) -> *mut T spec rows { specs.fields.Reads 0 self-source.name result-source.name } { x }
    pub fn logs(&self) -> usize always io { specs.Follows io.log } ensures io { specs.Opens result } { 3 }
    pub fn clear(&mut self) { }
    pub fn never(self) -> ! { loop {} }
    pub fn nothing(&self) -> () { }
    pub fn makes(&self) -> Secret { Secret }
    pub(crate) fn inside(&self) -> usize { 3 }
    fn own(&self) -> usize { 3 }
    #[test] pub fn a_test() -> u8 { 1 }
    pub unsafe extern "C" fn c(&self) -> u8 { 1 }
}
impl Own { pub fn of_a_private_type() -> u8 { 1 } }
impl List<u8> { pub fn sum(&self) -> u8 { 1 } }
pub fn free(x: &mut u8) ensures { x.new ≡ x.old } { }
pub fn pinned(x: Pin<&mut u8>, y: &u8) { }
#[cfg(test)]
mod tests { pub fn in_tests() -> u8 { 1 } }
"""

OTHERS = {
    "hidden.rt": "pub fn shown() -> u8 { 1 }\npub fn not_shown() -> u8 { 1 }",
    "private.rt": """
pub struct Named;
impl Named { pub fn get(&self) -> u8 { 1 } }
pub struct Secret;
impl Secret { pub fn told(&self) -> u8 { 1 } }
pub struct Unnamed;
impl Unnamed { pub fn lost(&self) -> u8 { 1 } }
pub fn inner() -> u8 { 1 }
""",
    "intrinsics.rt": "pub fn add(x: u8) -> u8;",
    "lang.rt": "pub mod rust;",
    "lang/rust.rt": "pub fn loose() -> bool { true }",
    "macros.rt": """
macro_rules! numbers {
    ($($T:ident, $most:literal;)*) => {$(
        impl $T {
            pub fn most(self) -> $T { $most }
            pub fn least(self) -> $T ensures { result ≡ 0 } { 0 }
        }
    )*};
    (one $name:ident) => { pub fn $name() -> u8 { 1 } };
}
numbers! { u8, 255; }
""",
}


def make(folder, files):
    for name, text in files.items():
        path = os.path.join(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        files = {"core/src/lib.rt": CORE, "core/src/iter.rt": ITER, "core/src/list.rt": LIST}
        files.update({"core/src/" + name: text for name, text in OTHERS.items()})
        files["alloc/src/lib.rt"] = "use core::iter::Iterator;\npub struct Boxes;\nimpl Iterator for Boxes { type Item = u8; fn next(&mut self) -> Option<u8> { None } }"
        make(cls.folder.name, files)
        cls.rows = library.survey(cls.folder.name)
        cls.lacks = {row.path: row.lacks for row in cls.rows}

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def lacks_of(self, name):
        return self.lacks["core::list::<List<T>>::" + name]

    def test_a_root_that_is_not_a_folder_or_has_no_function_is_refused_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "empty"))  # a folder that exists, as the library's own would if it moved
            for root in (os.path.join(tmp, "nope"), os.path.abspath(__file__), os.path.join(tmp, "empty")):
                for flags in (["--check"], ["--write"], ["--silent"]):
                    with self.subTest(root=root, flags=flags), mock.patch.object(library, "write") as write, \
                         contextlib.redirect_stdout(io.StringIO()) as out:
                        self.assertEqual(library.main(["--root", root] + flags), 1)
                        self.assertRegex(out.getvalue(), "library folder does not exist|no public function found there")
                        write.assert_not_called()  # --write would have emptied silent.txt and the table

    def test_a_json_file_that_cannot_be_written_is_one_line(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out, \
             mock.patch.object(library, "survey", return_value=[mock.Mock(**{"as_dict.return_value": {}})]):
            self.assertEqual(library.main(["--root", tmp, "--json", tmp]), 1)  # a folder
            self.assertEqual(library.main(["--root", tmp, "--json", os.path.join(tmp, "no", "x.json")]), 1)
        self.assertEqual(out.getvalue().count("cannot be written"), 2)

    def test_a_result_that_no_clause_names(self):
        self.assertEqual(self.lacks_of("len"), [])
        self.assertEqual(self.lacks_of("a_field"), ["result"])
        self.assertEqual(self.lacks_of("c"), ["result"])

    def test_a_changed_parameter_that_no_clause_names(self):
        self.assertEqual(self.lacks_of("clear"), ["self"])
        self.assertEqual(self.lacks_of("both"), ["by"])
        self.assertEqual(self.lacks["core::list::free"], [])
        self.assertEqual(self.lacks["core::iter::Iterator::by_ref"], [])

    def test_outer_mutable_loan_including_pin_syntax(self):
        source = """
pub trait Run {
    fn poll(&pin mut self, cx: &mut Context);
    fn other<'a>(self: Pin<&'a mut Self>);
    fn explicit(self: core::pin::Pin::<&mut Self>);
    fn shared(self: Pin<&Wrap<&mut Self>>);
}
pub fn apply<'a>(dst: &'a pin mut [u8], src: &pin const [u8], #[cfg(unix)] raw: (&mut u8)) {}
pub fn pair(parts: (&mut u8, &u8)) {}
pub fn pin<'a>(x: Pin<&'a mut u8>, y: (core::pin::Pin<(&mut u8)>), nested: Wrap<Pin<&mut u8>>) {}
pub fn not_loans(pair: Pin<(&mut u8, &u8)>, wrapped: Option<(&mut u8,)>, shared: &Pin<&mut u8>) {}
"""
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"core/src/lib.rt": source})
            missing = {row.name: row.lacks for row in library.survey(folder)}
        self.assertEqual(missing, {"poll": ["self", "cx"], "other": ["self"], "shared": [],
                                   "explicit": ["self"], "apply": ["dst", "raw"], "pair": ["parts.0"],
                                   "pin": ["x", "y"], "not_loans": []})

    def test_tuple_loans_are_checked_separately(self):
        source = """
pub fn write_through(t: (u8, &mut u8, bool)) ensures { t.1.new ≡ t.0 } { *t.1 = t.0; }
pub fn leave_both(cells: (&mut dyn Cell, &mut dyn Cell))
    ensures { cells.1.new ≡ cells.1.old } {}
pub fn old_only(t: (&mut u8,)) -> u8 ensures { result ≡ t.0.old } { *t.0 }
pub fn mixed<'a>(p: (Pin<&'a mut T>, (&u8, &pin mut T), &(&mut T,)))
    ensures { p.0.new ≡ p.0.old } ensures { q.p.1.1.new ≡ p.1.1.old } {}
pub fn whole(p: ((&mut T, &mut T), &mut T)) ensures { specs.kept p.0 } {}
pub fn outer(p: &mut (&mut u8, &mut u8)) {}
"""
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"core/src/lib.rt": source})
            rows = library.survey(folder)
        self.assertEqual(library.silent_lines(rows), [
            "core::leave_both: cells.0", "core::mixed: p.1.1", "core::old_only: t.0",
            "core::outer: p", "core::whole: p.1",
        ])
        self.assertEqual([r.as_dict()["said"] for r in rows if r.name == "write_through"], [["t.1"]])
        self.assertIn("`core::leave_both: cells.0", library.compare(rows, [])[0][0])

    def test_grouped_projections_name_only_the_loan_they_write(self):
        source = """
pub fn left(p: (&mut u8, &mut u8)) ensures { (p).0.new ≡ (p).0.old } {}
pub fn deep(p: (u8, (&mut u8, &mut u8))) ensures { ((p.1).0).new ≡ p.0 } {}
pub fn read(p: (&mut u8,)) -> u8 ensures { result ≡ (p.0).old } { *p.0 }
pub fn both(p: (&mut u8, &mut u8)) ensures { (specs.pair p).0 } {}
"""
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"core/src/lib.rt": source})
            self.assertEqual(library.silent_lines(library.survey(folder)), [
                "core::deep: p.1.1", "core::left: p.1", "core::read: p.0",
            ])

    def test_what_a_parameter_was_is_no_output(self):
        self.assertEqual(self.lacks_of("old_only"), ["result", "self"])

    def test_a_name_after_a_binder_counts_and_a_field_does_not(self):
        self.assertEqual(self.lacks_of("under_a_binder"), [])
        self.assertEqual(self.lacks_of("a_field"), ["result"])

    def test_raw_and_io_clauses_count(self):
        self.assertEqual([self.lacks_of(n) for n in ("raw", "rows", "logs")], [[], [], []])

    def test_a_function_that_gives_nothing_back_is_not_asked(self):
        for name in ("never", "nothing"):
            row = next(r for r in self.rows if r.path.endswith("::" + name))
            self.assertEqual((row.said, library.state([row])), ({}, "-"))

    def test_only_what_can_be_called_from_outside(self):
        names = {row.name for row in self.rows}
        self.assertTrue({"shown", "inner", "get", "told", "sum"} <= names)
        out = {"inside", "own", "of_a_private_type", "not_shown", "lost", "a_test", "in_tests", "in_a_comment", "in_a_string", "in_a_body"}
        self.assertEqual(names & out, set())

    def test_intrinsics_and_loose_comparisons_are_left_out(self):
        self.assertEqual({row.name for row in self.rows} & {"add", "loose"}, set())

    def test_what_a_macro_writes_is_listed_once(self):
        self.assertEqual(self.lacks["core::macros::numbers!::<$T>::most"], ["result"])
        self.assertEqual(self.lacks["core::macros::numbers!::<$T>::least"], [])
        self.assertEqual(self.lacks["core::macros::numbers!::$name"], ["result"])

    def test_a_facade_can_reexport_a_name_through_a_long_import_chain(self):
        with tempfile.TemporaryDirectory() as folder:
            source = ["mod m0 { pub fn value() -> u8 { 7 } pub fn other() -> u8 { 0 } }"]
            for n in range(1, 14):
                source.append("mod m%d { pub use crate::m%d::value; }" % (n, n - 1))
            source.append("pub use m13::value as from_facade;")
            make(folder, {"core/src/lib.rt": "\n".join(source)})
            self.assertEqual(library.silent_lines(library.survey(folder)), ["core::m0::value: result"])

    def test_shared_glob_misses_leave_room_for_the_last_route(self):
        levels = 17
        source = ["mod a0 {} mod b0 {}"]
        for n in range(1, levels + 1):
            imports = "pub use crate::a%d::*; pub use crate::b%d::*;" % (n - 1, n - 1)
            source.append("mod a%d { %s } mod b%d { %s }" % (n, imports, n, imports))
        source.append("mod source { pub fn value() -> u8 { 7 } }")
        source.append("mod api { pub use crate::a%d::*; pub use crate::source::*; } pub use api::value;" % levels)
        # Two modules with two edges per level. Count even cache hits; do not
        # let a correct answer after an exponential walk pass this regression.
        lookup, visits = library.Library.lookup, 0

        def counted(lib, module, name, depth=0):
            nonlocal visits
            if name == "value":
                visits += 1
                self.assertLessEqual(visits, 8 * levels)
            return lookup(lib, module, name, depth)

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(library.Library, "lookup", counted):
            make(folder, {"core/src/lib.rt": "\n".join(source)})
            self.assertEqual(library.silent_lines(library.survey(folder)), ["core::source::value: result"])

    def test_an_exhausted_import_chain_is_not_an_empty_survey(self):
        source = ["mod m0 { pub fn value() -> u8 { 7 } }"]
        for n in range(1, 55):
            source.append("mod m%d { pub use crate::m%d::value; }" % (n, n - 1))
        source.append("pub use m54::value;")
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"core/src/lib.rt": "\n".join(source)})
            with self.assertRaisesRegex(ValueError, "too many imports"):
                library.survey(folder)
            with mock.patch.object(library, "write") as write, contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(library.main(["--root", folder, "--write"]), 1)
                self.assertIn("too many imports", out.getvalue())
                write.assert_not_called()

    def test_a_glob_cycle_leaves_the_other_route_open(self):
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"core/src/lib.rt": """
                mod a { pub use crate::b::*; pub use crate::source::*; }
                mod b { pub use crate::a::*; }
                mod source { pub fn value() -> u8 { 1 } pub fn hidden() -> u8 { 2 } }
                pub use a::value;
            """})
            self.assertEqual(library.silent_lines(library.survey(folder)), ["core::source::value: result"])

    def test_a_cycle_cut_is_not_a_cached_miss_for_the_other_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"core/src/lib.rt": """
                mod a { pub use crate::b::*; pub use crate::source::*; }
                mod b { pub use crate::a::*; }
                mod source { pub fn value() -> u8 { 1 } }
                pub use a::value;
            """})
            lib = library.Library(folder)
            root = lib.crates["core"]
            self.assertIs(lib.resolve(root, ["b", "value"]), root.children["source"].names["value"])

    def test_a_glob_value_does_not_hide_a_crate_prefix(self):
        alloc = """pub mod alloc {
            pub fn alloc() {}
            pub trait Read {
                ghost gives: { Self → ℕ → Self → Type 0 } = { λ _ _ _. Unit {0} };
                fn get(&mut self) -> u8 ensures { gives self.old result self.new };
            }
        }"""
        for root in ("::", ""):
            for route in ("alloc", "more"):
                with self.subTest(root=root, route=route), tempfile.TemporaryDirectory() as folder:
                    facade = """pub mod alloc { pub use %salloc::alloc::*; }
                        mod more { pub use crate::alloc::Read; }
                        use crate::%s::Read;
                        pub struct Missing;
                        impl Read for Missing { fn get(&mut self) -> u8 { 0 } }""" % (root, route)
                    make(folder, {"alloc/src/lib.rt": alloc, "std/src/lib.rt": facade})
                    self.assertIn("std::<Missing as Read>::get: result, self", library.silent_lines(library.survey(folder)))

    def test_following_cyclic_misses_has_a_work_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"core/src/lib.rt": """
                mod a { pub use crate::b::*; pub use crate::c::*; }
                mod b { pub use crate::a::*; pub use crate::c::*; }
                mod c { pub use crate::a::*; pub use crate::b::*; }
                pub use a::missing;
            """})
            # Four modules fit; entering the fifth uncached lookup does not.
            with mock.patch.object(library, "MOST_MODULES", 4):
                with self.assertRaisesRegex(ValueError, "too many import lookups"):
                    library.survey(folder)
    def test_methods_of_a_supertrait_in_a_private_module(self):
        source = """
mod hidden {
    pub trait Base { fn tag() -> usize; }
    pub trait Other { fn missing() -> usize; }
}
use hidden::Base;
pub trait Visible: Base {}
"""
        with tempfile.TemporaryDirectory() as root:
            make(root, {"core/src/lib.rt": source})
            rows = library.survey(root)
            self.assertEqual(library.silent_lines(rows), ["core::hidden::Base::tag: result"])
            self.assertEqual(len(library.compare(rows, [])[0]), 1)

    def test_types_reached_through_a_signature(self):
        source = """
mod inner {
    pub struct Ticket;
    impl Ticket { pub fn id(&self) -> u8 { 8 } }
}
"""
        for signature, visible in [
            ("pub fn take(t: inner::Ticket) {}", True),
            ("pub fn take(t: inner::Ticket, n: u8) -> u8 { n }", True),
            ("pub struct S { #[doc = \"the ticket\"] pub t: inner::Ticket }", True),
            ("pub struct S(pub (inner::Ticket, u8));", True),
            ("pub struct S(pub (crate::inner::Ticket, u8));", True),
            ("pub struct S<F> where F: Fn(u8) { pub t: inner::Ticket, f: F }", True),
            ("pub enum E { A, B { t: inner::Ticket } }", True),
            ("pub enum E { A, B(inner::Ticket) }", True),
            ("pub struct S { t: &inner::Ticket }", False),
            ("pub struct S(pub(crate) inner::Ticket);", False),
            ("pub struct S { pub(in crate) t: inner::Ticket }", False),
            ("pub struct S(inner::Ticket);", False),
            ("use inner::Ticket; pub fn take(Ticket: u8) {}", False),
        ]:
            with self.subTest(signature=signature), tempfile.TemporaryDirectory() as root:
                make(root, {"core/src/lib.rt": source + signature})
                silent = library.silent_lines(library.survey(root))
                self.assertEqual("core::inner::Ticket::id: result" in silent, visible)

    def test_an_impl_is_silent_where_it_leaves_a_ghost_member_empty(self):
        silent = [path for path in self.lacks if " as " in path]
        self.assertEqual(silent, ["alloc::<Boxes as Iterator>::next", "core::iter::<Silent<T> as Iterator>::next"])
        self.assertEqual(self.lacks["core::iter::Iterator::size_hint"], ["result"])
        self.assertEqual(self.lacks["core::iter::Iterator::next"], [])

    def test_grouping_cannot_hide_an_empty_ghost_or_discard_a_real_promise(self):
        source = """
pub trait Read {
    ghost gives: { Self → ℕ → Self → Type 0 } = { (λ _ _ _. (Unit {0})) };
    fn get(&mut self) -> u8
        ensures { ((gives self.old result self.new) × (self.new ≡ self.old)) };
}
pub struct Missing;
impl Read for Missing { fn get(&mut self) -> u8 { 0 } }
pub struct Specified;
impl Read for Specified {
    ghost gives = { λ _ n _. n ≡ 1 };
    fn get(&mut self) -> u8 { 1 }
}
"""
        with tempfile.TemporaryDirectory() as root:
            make(root, {"core/src/lib.rt": source})
            rows = library.survey(root)
            self.assertEqual(library.silent_lines(rows), ["core::<Missing as Read>::get: result"])
            self.assertEqual(len(library.compare(rows, [])[0]), 1)

    def test_a_default_with_one_real_factor_is_not_empty(self):
        def empty(body):
            return library.is_vacuous([word for word, _ in library.rt_tokens(body)])

        self.assertTrue(empty("λ _. (⊤ × Unit {l})"))
        self.assertFalse(empty("λ x. (Unit {l} × P x {l})"))

    def test_only_the_empty_part_of_a_nested_product_is_ignored(self):
        source = ITER.replace("next_gives self.old result self.new",
                              "(result ≡ None) × ((next_gives self.old result self.new) × ⊤)")
        with tempfile.TemporaryDirectory() as root:
            make(root, {"core/src/lib.rt": source})
            self.assertIn("core::<Silent<T> as Iterator>::next: self", library.silent_lines(library.survey(root)))

    def test_a_row_says_where_the_function_is(self):
        row = next(r for r in self.rows if r.name == "clear").as_dict()
        line = LIST[: LIST.index("pub fn clear")].count("\n") + 1
        self.assertEqual((row["file"], row["line"], row["says"], row["unsaid"]), ("rattle/library/core/src/list.rt", line, "none", ["self"]))

    def test_a_module_is_all_some_or_none(self):
        text = library.table(self.rows)
        self.assertIn("| `core::list` | some |", text)
        self.assertIn("| `core::hidden` | none |", text)

    def run_with(self, lines, *words):
        """What a run with this list returns and prints, and the list after it."""
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as out:
            paths = {"SILENT": os.path.join(folder, "silent.txt"), "TABLE": os.path.join(folder, "LIBRARY.md")}
            with mock.patch.multiple(library, **paths):
                if lines is not None:
                    library.write(paths["SILENT"], "# a comment\n" + "".join(line + "\n" for line in lines))
                return library.main(["--root", self.folder.name, *words]), out.getvalue(), library.read_list()

    def test_a_new_silent_function_fails_and_is_told_what_to_do(self):
        listed = library.silent_lines(self.rows)
        self.assertEqual(self.run_with(listed, "--check")[0], 0)
        code, out, _ = self.run_with(listed[1:], "--check")
        self.assertEqual(code, 1)
        first = out.splitlines()[0]
        self.assertTrue(first.startswith("rattle/library/alloc/src/lib.rt:3: no `ensures` of `alloc::<Boxes as Iterator>::next` speaks of `result` or `self`, so write one"))
        self.assertIn(library.EXAMPLE, first)
        self.assertTrue(first.endswith("`alloc::<Boxes as Iterator>::next: result, self  # WHY`"))

    def test_the_line_that_the_message_gives_is_taken(self):
        listed = library.silent_lines(self.rows)
        self.assertEqual(self.run_with([listed[0] + "  # a program of its own: it says why"] + listed[1:], "--check")[0], 0)

    def test_a_line_that_is_no_longer_true_is_only_a_note(self):
        gone = "core::list::<List<T>>::len: result  # once"
        code, out, _ = self.run_with(library.silent_lines(self.rows) + [gone], "--check")
        self.assertEqual(code, 0)
        self.assertIn("note: ", out)
        self.assertIn(gone, out)

    def test_a_listed_function_may_not_lose_more(self):
        listed = [line.replace("old_only: result, self", "old_only: self") for line in library.silent_lines(self.rows)]
        code, out, _ = self.run_with(listed, "--check")
        self.assertEqual(code, 1)
        self.assertIn("`core::list::<List<T>>::old_only` speaks of `result`, so", out)

    def test_write_shortens_the_list_and_never_adds_to_it(self):
        silent = library.silent_lines(self.rows)
        listed = ["core::list::<List<T>>::len: result", silent[2] + "  # kept", silent[1].replace(": ", ": len, "), silent[0]]
        self.assertEqual(self.run_with(listed, "--write")[2], [silent[0], silent[1], silent[2] + "  # kept"])
        self.assertEqual(self.run_with(None, "--write")[2], silent)

    def test_count_generic_calls_but_not_references_to_methods(self):
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"a.rs": """
                let _ = Vec::<Vec<u8>>::new();
                let _ = Vec::<fn() -> u8>::with_capacity(3);
                let _ = x.collect::<Vec<_>>();
                let _ = List::<u8>::clear::<Option<_>>(&mut xs);
                let clear = List::clear::<u8>;
                let _ = List::clear::<u16
            """})
            dot, qualified = library.count_calls([folder])
        self.assertEqual(dot, {"collect": 1})
        self.assertEqual(qualified, {("Vec", "new"): 1, ("Vec", "with_capacity"): 1, ("List", "clear"): 1})

    def test_incomplete_type_arguments_leave_later_calls_visible(self):
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"a.rs": "x.pending::<" * 500 + "Vec::<[u8; { 1 << 3 }]>::new(); "
                                      "a.convert::<fn(Option<u8>) -> u8>(); Box::<{ 8 >> 1 }>::make();"})
            self.assertEqual(library.count_calls([folder]),
                             ({"convert": 1}, {("Vec", "new"): 1, ("Box", "make"): 1}))
    def test_calls_are_counted_by_owner_and_by_name(self):
        with tempfile.TemporaryDirectory() as programs:
            make(programs, {"a.rs": 'fn main() { l.clear(); List::clear(&mut l); // l.clear()\n let s = "l.clear()"; }', "b.txt": "l.clear()"})
            ranked = library.ranked(self.rows, [programs])
        self.assertEqual((ranked[0][0], ranked[0][1].name), (2, "clear"))

    def test_a_path_module_reexports_its_neighbors_not_the_namesake_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {
                "core/src/lib.rt": '#[path = "compat/entry.rt"] mod platform; pub use platform::export;',
                "core/src/compat/entry.rt": "mod raw; pub use raw::read as export;",
                "core/src/compat/raw.rt": "pub fn read() -> u32 { 7 }",
                "core/src/platform/raw.rt": "pub fn read() -> u32 ensures { result ≡ 0 } { 0 }",
            })
            row, = library.survey(folder)
            self.assertEqual((row.file, row.lacks), ("core/src/compat/raw.rt", ["result"]))

    def test_an_inline_path_sets_the_base_for_its_own_path_attributes(self):
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {
                "core/src/lib.rt": "pub mod outer;",
                "core/src/outer.rt": '#[path = "v2"] pub mod api { pub mod raw; #[path = "read.rt"] pub mod from; }',
                "core/src/v2/raw.rt": "pub fn raw() -> u8 { 1 }",
                "core/src/v2/read.rt": "pub fn read() -> u8 { 2 }",
                "core/src/read.rt": "pub fn unrelated() -> u8 { 3 }",
            })
            self.assertEqual(sorted(r.file for r in library.survey(folder)),
                             ["core/src/v2/raw.rt", "core/src/v2/read.rt"])

    def test_named_modules_and_paths_in_the_rust_dialect(self):
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {
                "core/src/lib.rt": "pub mod a; pub mod front;",
                "core/src/a.rt": "pub mod b;",
                "core/src/a/b.rt": "pub fn sibling() -> u8 { 1 }",
                "core/src/b.rt": "pub fn unrelated() -> u8 { 2 }",
                "core/src/front.rs": '#[path = r#"v2/entry.rs"#] pub mod api;',
                "core/src/v2/entry.rs": 'pub mod helpers; #[path = r"inline"] pub mod nested { pub mod leaf; }',
                "core/src/v2/helpers/mod.rs": "pub fn helper() -> u8 { 1 }",
                "core/src/v2/inline/leaf.rs": "pub fn leaf() -> u8 { 2 }",
            })
            self.assertEqual(sorted(r.file for r in library.survey(folder)),
                             ["core/src/a/b.rt", "core/src/v2/helpers/mod.rs", "core/src/v2/inline/leaf.rs"])

    def test_a_link_that_is_kept_as_text_is_followed(self):
        with tempfile.TemporaryDirectory() as folder:
            make(folder, {"core/src/lib.rt": "pub mod a;", "core/src/a.rt": "../../other/a.rt", "other/a.rt": "pub fn one() -> u8 { 1 }"})
            self.assertEqual([row.path for row in library.survey(folder)], ["core::a::one"])


class Expansion(unittest.TestCase):
    """Each `mod` declaration loads its file again: two on each level double the work with each level."""

    def test_modules_that_double_on_each_level_are_refused(self):
        files = {"core/src/lib.rt": '#[path = "l1.rt"]\nmod a;\n#[path = "l1.rt"]\nmod b;\n'}
        for i in range(1, 9):
            files["core/src/l%d.rt" % i] = '#[path = "l%d.rt"]\nmod a;\n#[path = "l%d.rt"]\nmod b;\n' % (i + 1, i + 1)
        files["core/src/l9.rt"] = ""
        with tempfile.TemporaryDirectory() as root:
            make(root, files)
            self.assertEqual(len(library.Library(root, ("core",)).modules), 1023)
            with mock.patch.object(library, "MOST_MODULES", 100), self.assertRaisesRegex(ValueError, "more than 100 modules"):
                library.Library(root, ("core",))
            with mock.patch.object(library, "MOST_DEPTH", 4), self.assertRaisesRegex(ValueError, "deep"):
                library.Library(root, ("core",))
            with mock.patch.object(library, "MOST_CHARS", 1000), self.assertRaisesRegex(ValueError, "characters"):
                library.Library(root, ("core",))

    def test_a_module_that_declares_itself_ends(self):
        with tempfile.TemporaryDirectory() as root:
            make(root, {"core/src/lib.rt": '#[path = "lib.rt"]\nmod a;\n'})
            with self.assertRaisesRegex(ValueError, "deep"):
                library.Library(root, ("core",))


if __name__ == "__main__":
    unittest.main()
