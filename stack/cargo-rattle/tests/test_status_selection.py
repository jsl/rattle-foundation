# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for the selection in `cargo rattle status`: the target, the conditions of `cfg` and the files that the compiler
listed of each crate (`contract-list`, which `prove` runs), as the record keeps them and as `status` shows them.

The record is written by `prove` itself, with a stand-in compiler, and edited by hand where a test is about a record that
no run leaves. What the stand-in lists for the program below is what real compilers write for it (see `crate_line`). A last
layer runs the real compiler, and only when $RATTLE_COMPILER names a package that has a `prove/` folder. `Controls` plants
faults in the checks and shows that a test above it would then fail.

Run: python3 -m unittest test_status_selection -v
"""

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_build import write
from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
import test_status
from test_prove import REAL, TACTIC, ProveBase
from test_prove_kept import KeptBase
from test_status import Writer, write_package

SOURCES = {"src/main.rt": "#[total]\nfn main() {}\nmod low;\n#[cfg(test)]\nmod tests;\n",
           "src/low.rt": "pub fn g() {}\n", "src/tests.rt": "#[test]\nfn t() {}\n"}
CFG = ["debug_assertions", 'panic="abort"', 'target_abi=""', 'target_arch="x86_64"', 'target_endian="little"',
       'target_env=""', 'target_family="unix"', 'target_has_atomic="16"', 'target_has_atomic="32"',
       'target_has_atomic="64"', 'target_has_atomic="8"', 'target_has_atomic="ptr"', 'target_os="linux"',
       'target_pointer_width="64"', 'target_vendor="unknown"', "unix"]
LISTED = "as the compiler listed it in the proof run that the verdict is from"
EARLIER = "as the compiler listed it in the last proof run (this crate is under no verdict that counts now)"
FAILED = {"state": "failed", "why": "refused"}
TAKEN, NOT_RUN = {"state": "absent", "why": "taken"}, {"state": "absent", "why": "not-run"}
SLOTS = ("without_tests", "with_tests")


def unusable(why):
    return {"state": "unusable", "why": why}


def crate_line(crate="app", tests=False, cfg=True, **other):
    """The line of the crate that a compiler writes for SOURCES in the copy that `prove` makes. Without `cfg` it is, but
    for the spaces, the line of the compiler of main at 495752712b77, and with it that of the same compiler with the
    key of #720. A `cfg` that is no truth value is written as it is."""
    names = [("main", crate), ("low", crate + "::low")] + ([("tests", crate + "::tests")] if tests else [])
    line = {"reason": "crate", "version": 1, "crate": crate, "target": "x86_64-linux", "tests": tests,
            "cfg": sorted(CFG + ["test"] * tests), "marks": [], "unconfined": False,
            "files": [{"path": "target/prove/in/%s/src/%s.rt" % (crate, file), "module": module}
                      for file, module in names],
            "included_files": [], "built_in_reads": []}
    if cfg is False:
        del line["cfg"]
    elif cfg is not True:
        line["cfg"] = cfg
    return dict(line, **other)


def entry(crate="app", tests=False, cfg=True, **other):
    """What the record keeps of that line."""
    line = crate_line(crate, tests, cfg)
    return dict({"state": "listed", "cfg": line.get("cfg")},
                **{key: line[key] for key in ("target", "tests", "files", "included_files")}, **other)


def without(value, key):
    return {k: v for k, v in value.items() if k != key}


class Lister(Writer):
    """The stand-in, whose lists have the line of the crate. `ends` is {with the tests: how that list ends}."""

    def __init__(self):
        super().__init__()
        self.crate_lines = lambda crate, tests: [crate_line(crate, tests)]
        self.ends = {}

    def __call__(self, command, cwd, env, what):
        how = self.ends.get("--tests" in command) if command[1] == "contract-list" else None
        if how == "timed-out":
            self.lists.append(list(command))
            raise cargo_rattle.StepTimedOut("the %s took too long" % what)
        result = None
        with mock.patch.object(self, "list_ends", how or self.list_ends):
            result = super().__call__(command, cwd, env, what)
        if how in ("not JSON", "other version"):
            path = Path(command[command.index("--output") + 1])
            path.write_text("{\n" if how == "not JSON" else '{"reason": "contracts-finished", "version": 2}\n')
        return result


class SelectionBase(ProveBase):
    stored, project_of, stored_record = (getattr(test_status.StatusTests, name) for name in
                                         ("stored", "project_of", "stored_record"))
    keep, status, report, verdict, edit = (getattr(test_status.StatusTests, name) for name in
                                           ("keep", "status", "report", "verdict", "edit"))

    def setUp(self):
        super().setUp()
        self.exec = Lister()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = self.work / "pkg"
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, SOURCES)

    def kept(self, crate="app"):
        return self.stored_record()["listings"]["crates"][crate]

    def selection(self, crate="app", *argv):
        report = json.loads(self.status("--json", *argv))
        return next(c["selection"] for c in report["crates"] if c["name"] == crate)

    def states(self, *argv):
        return {slot: e["state"] for slot, e in self.selection(*argv)["entries"].items()}

    def lines(self, *argv):
        """The lines of `status` about selections, without the sentence at its end."""
        return [line for line in self.status(*argv).splitlines() if line.startswith("  selection ")]

    def put_entries(self, slots, crate="app", **record):
        """Keeps the record of the last proof with SLOTS in the place of the entries of CRATE."""
        found = dict(self.stored_record(), **record)
        found["listings"]["crates"][crate] = slots
        self.keep(found)


class WhatIsKept(SelectionBase):
    def test_five_keys_of_the_line_are_kept_for_each_test_setting_and_both_copies_agree(self):
        self.exec.crate_lines = lambda crate, tests: [crate_line(
            crate, tests, built_in_reads=[{"text": 'env!("KEY")'}], added="later",
            files=[dict(f, added=1) for f in crate_line(crate, tests)["files"]])]
        self.verdict()
        record = self.stored_record()
        self.assertEqual(record["listings"], {"format": 1, "crates": {
            "app": {"without_tests": entry(), "with_tests": entry(tests=True)}}})
        self.assertEqual(json.loads((self.dir / "target/prove/record.json").read_text(encoding="utf-8")), record)
        self.assertEqual(record["format"], 1)

    def test_a_line_without_cfg_is_kept_as_one_that_had_no_such_key(self):
        self.exec.crate_lines = lambda crate, tests: [crate_line(crate, tests, cfg=False)]
        self.verdict()
        self.assertEqual(self.kept(), {"without_tests": entry(cfg=False), "with_tests": entry(tests=True, cfg=False)})
        self.assertIsNone(self.kept()["without_tests"]["cfg"])

    def test_a_dependency_of_another_package_has_one_entry_unless_its_tests_are_proved(self):
        dep = self.work / "dep"
        write(dep / "Rattle.json", json.dumps({"name": "dep", "version": "0.1.0", "crates": {
            "dep": {"path": ".", "deps": ["std"]}}}))
        write(dep / "src/lib.rt", "pub fn f() {}\n")
        write(self.dir / "Rattle.json", json.dumps({"name": "app", "version": "0.1.0", "crates": {
            "app": {"path": ".", "deps": ["std", "dep"]}}, "packages": {"dep": {"version": "0.1.0", "path": "../dep"}}}))
        self.verdict()
        self.assertEqual(list(self.kept("dep")), ["without_tests"])
        self.assertEqual(self.states("dep", "--all"), {"without_tests": "listed"})
        self.assertEqual(self.prove(self.dir, "-p", "dep")[0], 0)
        self.assertEqual(self.states("dep", "--all"), {"without_tests": "listed", "with_tests": "listed"})

    def test_a_list_that_is_not_whole_is_kept_as_failed_and_the_second_does_not_run_after_the_first(self):
        for how, why in (("refused", "refused"), ("nothing", "no-whole-list"), ("cut", "no-whole-list"),
                         ("not JSON", "no-whole-list"), ("other version", "no-whole-list"), ("timed-out", "timed-out")):
            with self.subTest(how):
                failed = {"state": "failed", "why": why}
                self.exec.lists.clear()
                self.exec.ends = {False: how}
                self.verdict()
                self.assertEqual(self.kept(), {"without_tests": failed, "with_tests": NOT_RUN})
                self.assertEqual(len(self.exec.lists), 1)
                self.exec.ends = {True: how}
                self.verdict()
                self.assertEqual(self.kept(), {"without_tests": entry(), "with_tests": failed})
                self.assertEqual(self.states(), {"without_tests": "listed", "with_tests": "failed"})

    def test_a_whole_list_whose_line_cannot_be_kept_is_unusable_and_the_second_still_runs(self):
        good = crate_line()
        for label, lines, why in (
                ("none", [], "crate-line"), ("two", [good, good], "crate-line"),
                ("another crate", [crate_line("other")], "other-crate"),
                ("another target", [crate_line(target="x86_64-windows")], "other-target"),
                ("the other setting", [crate_line(tests=True)], "other-tests"),
                ("cfg null", [dict(good, cfg=None)], "shape"), ("cfg text", [dict(good, cfg="unix")], "shape"),
                ("no target", [without(good, "target")], "shape"), ("no files", [dict(good, files=[])], "shape"),
                ("files text", [dict(good, files="src")], "shape"), ("a file text", [dict(good, files=["src"])], "shape"),
                ("no included_files", [without(good, "included_files")], "shape"),
                ("tests 0", [dict(good, tests=0)], "shape"),
                ("too large", [dict(good, cfg=["x" * cargo_rattle._LISTING_BYTES])], "too-large")):
            with self.subTest(label):
                self.exec.lists.clear()
                self.exec.crate_lines = lambda crate, tests: [crate_line(tests=True)] if tests else lines
                self.verdict()
                self.assertEqual(self.kept(), {"without_tests": unusable(why), "with_tests": entry(tests=True)})
                self.assertEqual(self.states(), {"without_tests": "unusable", "with_tests": "listed"})
                self.assertEqual(len(self.exec.lists), 2)

    def test_a_refused_proof_leaves_no_record_and_no_selection(self):
        self.verdict()
        self.exec.fail_on = "verdict"
        self.assertNotEqual(self.prove(self.dir)[0], 0)
        self.assertEqual(self.selection()["not_listed"], "no-record")

    def test_the_words_of_the_listing_are_these(self):
        """The line is compared with the record's target and with the test setting. A new word here, such as a target,
        needs a comparison of its own."""
        self.verdict()
        for command, tests in zip(self.exec.lists, ([], ["--tests"])):
            words = [w for i, w in enumerate(command) if w not in ("--interface", "--codegen-interface")
                     and command[i - 1] not in ("--interface", "--codegen-interface")]
            library = words[words.index("--library-crates") + 1]
            self.assertEqual(words[1:], ["contract-list", "--crate-name", "app"] + tests + [
                "--library-crates", library, "--output", words[-2], entry()["files"][0]["path"]])

    def test_a_run_says_and_does_the_same_with_and_without_the_line(self):
        """What `prove` prints, its JSON and its lists of foreign functions."""
        write(self.dir / "src/low.rt", 'unsafe extern "C" {\n    safe fn getpid() -> i32;\n}\n')
        self.exec.foreign = {"app": ["app::low::getpid"]}
        said = []
        for lines in (self.exec.crate_lines, None):
            self.exec.crate_lines = lines
            for argv in ((), ("--message-format", "json")):
                code, out, err = self.prove(self.dir, "--no-cache", *argv)
                said.append((code, re.sub(r"\d+\.\d+s?\b", "TIME", out), re.sub(r"\d+\.\d+s", "TIME", err)))
        self.assertEqual(said[:2], said[2:])
        self.assertIn("app::low::getpid", said[0][2])

    def test_no_compiler_text_and_no_source_text_reaches_the_record(self):
        self.exec.ends = {True: "refused"}
        self.exec.crate_lines = lambda crate, tests: [crate_line(crate, tests, built_in_reads=[{"text": "MARKED"}])]
        self.verdict()
        text = json.dumps(self.stored_record())
        self.assertNotIn("no list", text)  # the stand-in's error
        self.assertNotIn("MARKED", text)


class Size(SelectionBase):
    def filled(self, size):
        """A line whose entry takes SIZE bytes as JSON without spaces."""
        room = size - len(json.dumps(entry(cfg=True) | {"cfg": [""]}, separators=(",", ":")))
        return crate_line(cfg=["x" * room])

    def test_an_entry_may_have_its_size_and_not_one_byte_more(self):
        most = cargo_rattle._LISTING_BYTES
        for size, state in ((most, "listed"), (most + 1, "unusable")):
            self.exec.crate_lines = lambda crate, tests: [crate_line(tests=True) if tests else self.filled(size)]
            self.verdict()
            self.assertEqual(self.kept()["without_tests"]["state"], state)

    def test_the_size_is_that_of_the_text_that_is_written(self):
        """A letter that JSON writes as an escape takes six bytes."""
        self.exec.crate_lines = lambda crate, tests: [crate_line(tests=tests, cfg=["\u00e9" * 200000])]
        self.verdict()
        self.assertEqual(self.kept(), {slot: unusable("too-large") for slot in SLOTS})

    def test_lists_that_are_too_large_together_leave_todays_record_and_the_verdict_counts(self):
        with mock.patch.object(cargo_rattle.Prove, "with_listings", lambda self, record: record):
            self.assertEqual(self.prove(self.dir, "--no-cache")[0], 0)
            today = self.stored().read_bytes()
        self.exec.crate_lines = lambda crate, tests: [crate_line(crate, tests)]
        self.verdict()
        record = self.stored_record()
        listings = len(json.dumps(record["listings"], separators=(",", ":")))
        whole = json.loads(self.stored().read_text())  # what `status` reads, less what is dropped before the lists are
        del whole["record"]["selections"]
        whole = len(cargo_rattle._record_text(whole["project"], whole["record"]))
        real = cargo_rattle.Prove.with_listings
        for name, most, fits in (("_LISTINGS_BYTES", listings, True), ("_LISTINGS_BYTES", listings - 1, False),
                                 ("_PROVE_KIT_TEXT", whole, True), ("_PROVE_KIT_TEXT", whole - 1, False)):
            def bounded(prove, record, name=name, most=most):  # the kit is read under the same bound: patch it here only
                with mock.patch.object(cargo_rattle, name, most):
                    return real(prove, record)
            with self.subTest(name=name, fits=fits), mock.patch.object(cargo_rattle.Prove, "with_listings", bounded):
                code, _, err = self.prove(self.dir, "--no-cache")
                self.assertEqual(code, 0, err)
                self.assertEqual(err.count("will not show what the compiler listed"), 0 if fits else 1)
                self.assertEqual(self.stored().read_bytes() == today, not fits)
                report = self.report()
                self.assertEqual(report["crates"][0]["state"], "proved")
                self.assertEqual(report["crates"][0]["selection"]["not_listed"], None if fits else "no-listings")


class OneAnswer(SelectionBase):
    """An entry is `listed` only where `status` itself gave the crate the state `proved`."""

    def test_an_edit_makes_it_an_earlier_selection_and_the_old_bytes_make_it_count_again(self):
        self.verdict()
        self.assertEqual(self.selection(), {"not_listed": None, "entries": {
            "without_tests": entry(), "with_tests": entry(tests=True)}})
        self.edit("src/low.rt", "pub fn h() {}\n")
        self.assertEqual(self.selection()["entries"]["without_tests"], dict(entry(), state="earlier"))
        self.assertTrue(all(EARLIER in line for line in self.lines()))
        self.edit("src/low.rt", SOURCES["src/low.rt"])
        self.assertEqual(self.states(), dict.fromkeys(SLOTS, "listed"))
        self.assertTrue(all(LISTED in line for line in self.lines()))

    def test_a_library_alone_is_earlier_and_one_under_a_verdict_is_listed(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std", "base"]}, "base": {"path": "b", "deps": ["std"]},
                                 "lone": {"path": "l", "deps": ["std"]}},
                      {"b/src/lib.rt": "pub fn f() {}\n", "l/src/lib.rt": "pub fn f() {}\n"})
        self.verdict()
        self.assertEqual([self.states(c)["without_tests"] for c in ("app", "base", "lone")],
                         ["listed", "listed", "earlier"])

    def test_a_package_that_is_only_a_library_shows_it_and_says_nothing_new_of_the_record(self):
        (self.dir / "src/main.rt").rename(self.dir / "src/lib.rt")
        self.verdict()
        self.keep(dict(self.stored_record(), reused=3))
        self.assertEqual(self.states(), dict.fromkeys(SLOTS, "earlier"))
        self.assertNotIn("reused_steps", self.report())  # as before the selections: no program was checked by the record

    def test_a_setting_that_prove_refuses_makes_it_earlier(self):
        self.verdict()
        manifest = json.loads((self.dir / "Rattle.json").read_text(encoding="utf-8"))
        manifest["crates"]["app"]["proved"] = False
        write(self.dir / "Rattle.json", json.dumps(manifest))
        self.assertEqual(self.states(), dict.fromkeys(SLOTS, "earlier"))

    def test_on_windows_a_selection_is_earlier_and_no_line_sends_the_reader_to_prove(self):
        home = mock.patch.dict(os.environ, {"CARGO_RATTLE_HOME": str(self.work / "home")})  # one place on both systems
        home.start()
        self.addCleanup(home.stop)
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
            self.assertEqual(self.lines(), [
                "  selection not listed: proofs need Linux (nothing models Windows)"])
            self.assertEqual(self.selection(), {
                "not_listed": "no-proofs-here", "reason": "proofs need Linux (nothing models Windows)", "entries": {}})
        self.verdict()
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
            self.assertEqual(self.states(), dict.fromkeys(SLOTS, "earlier"))
            self.assertNotIn("cargo rattle prove", self.status())

    def test_what_is_not_a_list_reads_the_same_with_and_without_a_verdict(self):
        self.verdict()
        for slots in ({"without_tests": FAILED, "with_tests": NOT_RUN}, dict.fromkeys(SLOTS, unusable("shape"))):
            self.put_entries(slots)
            before = self.lines()
            self.edit("src/low.rt", "pub fn h() {}\n")
            self.assertEqual(self.lines(), before)
            self.edit("src/low.rt", SOURCES["src/low.rt"])

    def test_nothing_else_in_the_report_depends_on_the_listings(self):
        self.verdict()
        with_it = self.report()
        self.keep(without(self.stored_record(), "listings"))
        without_it = self.report()
        for report in (with_it, without_it):
            for crate in report["crates"]:
                del crate["selection"]
            self.assertEqual(report.pop("selection_says"), cargo_rattle._SELECTION_SAYS)
        self.assertEqual(with_it, without_it)

    def test_the_lines_under_a_build_do_not_change(self):
        self.verdict()
        lines = cargo_rattle.status_lines(self.report())
        self.assertEqual(len(lines), 3)
        self.assertNotIn("selection", "\n".join(lines))


class NoEntry(SelectionBase):
    def test_each_reason_for_no_record_is_said_and_no_entry_is_shown(self):
        self.verdict()
        record = self.stored_record()

        def damage():
            self.stored().write_text("{}", encoding="utf-8")
        for label, change, reason in (
                ("removed", lambda: self.stored().unlink(), "not proved here: run `cargo rattle prove`"),
                ("damaged", damage, "is damaged, cut short or not this project's"),
                ("another target", lambda: self.keep(dict(record, target="x86_64-windows")),
                 "the last proof does not name the expected target x86_64-linux"),
                ("open to others", lambda: os.chmod(self.stored(), 0o666), "can be written by others")):
            with self.subTest(label):
                self.keep(record)
                change()
                found = self.selection()
                self.assertEqual((found["not_listed"], found["entries"]), ("no-record", {}))
                self.assertIn(reason, found["reason"])
                self.assertEqual(self.lines(), [
                    "  selection not listed: no record of a proof run can be used (%s)" % found["reason"]])

    def test_a_record_without_listings_or_without_the_crate_or_with_listings_of_another_form(self):
        self.verdict()
        record = self.stored_record()
        crates = record["listings"]["crates"]
        for listings, word, line in (
                (None, "unreadable-listings", "the record's listings cannot be read"),
                ([], "unreadable-listings", "the record's listings cannot be read"),
                ({"crates": crates}, "unreadable-listings", "the record's listings cannot be read"),
                ({"format": 2, "crates": crates}, "unreadable-listings", "the record's listings cannot be read"),
                ({"format": True, "crates": crates}, "unreadable-listings", "the record's listings cannot be read"),
                ({"format": 1, "crates": []}, "unreadable-listings", "the record's listings cannot be read"),
                ({"format": 1, "crates": {}}, "no-entry", "the last proof run kept no listing of this crate")):
            with self.subTest(listings=str(listings)[:40]):
                self.keep(dict(record, listings=listings))
                self.assertEqual(self.selection(), {"not_listed": word, "entries": {}})
                self.assertEqual(self.lines(), ["  selection not listed: " + line])
        self.keep(without(record, "listings"))  # as an older `cargo rattle` leaves it
        self.assertEqual(self.selection(), {"not_listed": "no-listings", "entries": {}})
        self.assertEqual(self.lines(), [
            "  selection not listed: the record of the last proof run holds no listings"])
        self.assertEqual(self.report()["crates"][0]["state"], "proved")


class Pairs(SelectionBase):
    """What a run can leave of one crate, and nothing else."""

    def setUp(self):
        super().setUp()
        self.verdict()

    def test_each_pair_of_entries_is_one_that_a_run_leaves_or_a_contradiction(self):
        plain, tests = [entry(), entry(cfg=False), unusable("shape"), FAILED, NOT_RUN, TAKEN, None], [
            entry(tests=True), entry(tests=True, cfg=False), unusable("shape"), FAILED, NOT_RUN, TAKEN, None]
        fine = {(0, 0), (0, 2), (0, 3), (0, 6), (1, 1), (1, 2), (1, 3), (1, 6), (2, 0), (2, 1), (2, 2), (2, 3), (2, 6),
                (3, 4), (3, 6)}
        fine_taken = {(5, 5), (5, 6)}
        for taken, right in ((["other"], fine), (["app"], fine_taken)):
            for i, first in enumerate(plain):
                for j, second in enumerate(tests):
                    slots = {slot: e for slot, e in zip(SLOTS, (first, second)) if e is not None}
                    with self.subTest(slots=slots, taken=taken):
                        found = cargo_rattle._selection_of(dict(self.stored_record(), taken=taken, listings={
                            "format": 1, "crates": {"app": slots}}), None, "app", True, None)["entries"]
                        self.assertEqual(found, slots if (i, j) in right else {
                            slot: unusable("contradiction") for slot in SLOTS if slot in slots or slot == SLOTS[0]})

    def test_a_contradiction_is_said_for_each_entry_and_reaches_no_record(self):
        self.put_entries({"without_tests": entry(), "with_tests": NOT_RUN})
        self.assertEqual(self.lines(), [
            "  selection %s its tests not listed: what the last proof run kept of the compiler's line cannot be used (the "
            "entries contradict each other)" % word for word in ("without", "with")])
        self.put_entries({"without_tests": unusable("contradiction")})  # a word that no record holds
        self.assertEqual(self.selection()["entries"], {"without_tests": unusable("shape")})

    def test_a_slot_of_another_name_makes_the_crate_a_contradiction(self):
        self.put_entries({"without_tests": entry(), "with_tests": entry(tests=True), "erased": entry()})
        self.assertEqual(self.selection()["entries"], dict.fromkeys(SLOTS, unusable("contradiction")))

    def test_a_crate_that_is_no_map_has_the_wrong_shape(self):
        for value in (None, [], "x", 1):
            self.put_entries(value)
            self.assertEqual(self.selection()["entries"], {"without_tests": unusable("shape")})


class Closed(SelectionBase):
    def test_an_entry_that_is_not_as_prove_writes_it_is_unusable(self):
        good, file = entry(), {"path": "a", "module": "app"}
        shape = [None, "listed", [], {}, {"state": "listed"}, dict(good, state="proved"), dict(good, state=None),
                 dict(good, state=["listed"]), dict(good, state="earlier"), dict(good, added=1), dict(good, why="refused"),
                 dict(good, target=None), dict(good, tests=None), dict(good, tests=0), dict(good, cfg="unix"),
                 dict(good, cfg=[1]), dict(good, cfg=[None]), dict(good, cfg={}), dict(good, files=None),
                 dict(good, files=[]), dict(good, files=5), dict(good, files={"a": 1}), dict(good, files=["a"]), dict(good, files=[None]),
                 dict(good, files=[dict(file, path=None)]), dict(good, files=[dict(file, module=1)]),
                 dict(good, files=[{"path": "a"}]), dict(good, files=[dict(file, added=1)]),
                 dict(good, included_files=None), dict(good, included_files=[None]), {"state": "failed"},
                 dict(FAILED, why=None), dict(FAILED, why=["refused"]), dict(FAILED, why="shape"), dict(FAILED, more=1),
                 {"state": "absent", "why": "refused"}, {"state": "unusable", "why": "taken"}]
        shape += [without(good, key) for key in good]
        cases = [(value, "shape") for value in shape] + [
            (dict(good, target="x86_64-windows"), "other-target"), (entry(tests=True), "other-tests")]
        self.verdict()
        record = self.stored_record()
        for value, why in cases:
            with self.subTest(value=value):
                record["listings"]["crates"]["app"] = {"without_tests": value}
                found = cargo_rattle._selection_of(record, None, "app", True, None)
                self.assertEqual(found["entries"], {"without_tests": unusable(why)})
                self.assertEqual(len(cargo_rattle._selection_lines(found)), 1)
        for value in (dict(good, files=[dict(file, module=None)]), dict(good, cfg=[]), dict(good, cfg=["b", "a", ""]),
                      dict(good, cfg=["test"]), dict(good, files=[{"path": "", "module": ""}])):  # shown as it is
            record["listings"]["crates"]["app"] = {"without_tests": value}
            self.assertEqual(cargo_rattle._selection_of(record, None, "app", True, None)["entries"]["without_tests"], value)

    def test_a_cfg_that_was_lost_later_does_not_read_as_one_that_the_compiler_never_wrote(self):
        self.verdict()
        self.put_entries({"without_tests": without(entry(), "cfg"), "with_tests": entry(tests=True)})
        self.assertEqual(self.states(), {"without_tests": "unusable", "with_tests": "listed"})
        self.assertNotIn("no cfg", self.status())

    def test_a_record_that_names_no_target_gives_no_selection(self):
        self.verdict()
        self.keep(without(self.stored_record(), "target"))  # it still counts, as one from before the key
        self.assertEqual(self.selection()["entries"], dict.fromkeys(SLOTS, unusable("other-target")))

    def test_a_target_is_a_name_that_is_compared_and_printed(self):
        """Another target of proofs needs no change here: the name is made up, and the `cfg` is that of Linux."""
        self.exec.crate_lines = lambda crate, tests: [crate_line(crate, tests, target="phantom64-none")]
        with mock.patch.object(cargo_rattle, "PROOF_TARGET", "phantom64-none"):
            self.verdict()
            self.assertEqual(self.states(), dict.fromkeys(SLOTS, "listed"))
            self.assertIn('target "phantom64-none", cfg ["debug_assertions", ', self.lines()[0])
        self.verdict()
        self.assertEqual(self.kept(), dict.fromkeys(SLOTS, unusable("other-target")))


class Words(SelectionBase):
    CONDITIONS = "cfg [%s]" % ", ".join(json.dumps(value) for value in CFG)

    def test_a_listed_crate_as_a_person_sees_it(self):
        self.verdict()
        out = self.status().splitlines()
        at = out.index("  covered by the verdict of `app`")
        self.assertEqual(out[at + 1:at + 8], [
            '  selection without its tests, %s: target "x86_64-linux", %s, 2 source files, 0 included files'
            % (LISTED, self.CONDITIONS),
            '    "target/prove/in/app/src/main.rt" (module "app")',
            '    "target/prove/in/app/src/low.rt" (module "app::low")',
            '  selection with its tests, %s: target "x86_64-linux", %s, 3 source files, 0 included files'
            % (LISTED, self.CONDITIONS.replace('"unix"]', '"test", "unix"]')),
            '    "target/prove/in/app/src/main.rt" (module "app")',
            '    "target/prove/in/app/src/low.rt" (module "app::low")',
            '    "target/prove/in/app/src/tests.rt" (module "app::tests")'])
        self.assertEqual(out[-1], cargo_rattle._SELECTION_SAYS)

    def test_a_compiler_without_cfg_the_same_files_and_one_of_each(self):
        files = [{"path": "a.rs", "module": None}]
        self.exec.crate_lines = lambda crate, tests: [crate_line(crate, tests, cfg=False, files=files,
                                                                 included_files=["b.txt"])]
        self.verdict()
        tail = (': target "x86_64-linux", no cfg (the list of the compiler that ran then has no such key), '
                "1 source file, 1 included file")
        out = self.status().splitlines()
        at = out.index("  covered by the verdict of `app`")
        self.assertEqual(out[at + 1:at + 5], [
            "  selection without its tests, " + LISTED + tail, '    "a.rs" (named by a macro)', '    "b.txt" (included)',
            "  selection with its tests, " + LISTED + tail + ", the same files as without its tests"])

    def test_the_lines_come_before_those_of_the_files_for_another_target(self):
        write(self.dir / "src/low.windows.rt", "pub fn g() {}\n")
        self.verdict()
        out = self.status().splitlines()
        self.assertGreater(out.index("  unproved  src/low.windows.rt (file for another target)"),
                           out.index(self.lines()[1]))

    def test_each_reason_has_its_words(self):
        kept = "what the last proof run kept of the compiler's line cannot be used (%s)"
        failed = "the compiler's listing failed in the last proof run (%s)"
        for found, line in (
                (dict(FAILED), failed % "it did not exit with 0"),
                (dict(FAILED, why="timed-out"), failed % "it timed out"),
                (dict(FAILED, why="no-whole-list"), failed % "it gave no whole list"),
                (unusable("crate-line"), kept % "the list has not exactly one crate line"),
                (unusable("other-crate"), kept % "the line names another crate"),
                (unusable("other-target"), kept % "the line is not for the target of the record"),
                (unusable("other-tests"), kept % "the line is for the other test setting"),
                (unusable("shape"), kept % "a value has the wrong shape"), (unusable("too-large"), kept % "too large"),
                (unusable("contradiction"), kept % "the entries contradict each other"),
                (TAKEN, "the crate's results were taken from a folder of kept results, and no listing ran"),
                (NOT_RUN, "its listing did not run, because the one without its tests failed")):
            for slot, word in zip(SLOTS, ("without", "with")):
                self.assertEqual(cargo_rattle._selection_lines({"not_listed": None, "entries": {slot: found}}),
                                 ["selection %s its tests not listed: %s" % (word, line)])
        for words in cargo_rattle._LISTING_WHY.values():
            for word in words:
                self.assertRegex(word, r"\A[a-z-]+\Z")

    def test_text_of_the_line_is_quoted_and_starts_no_line_of_its_own(self):
        odd = 'x"\\\n  selection \u202e\u3164\ud800\x7f' + "y" * 300
        self.exec.crate_lines = lambda crate, tests: [crate_line(
            crate, tests, cfg=[odd], files=[{"path": odd, "module": odd}], included_files=[odd])]
        self.verdict()
        out = self.status()
        self.assertEqual(len(self.lines()), 2)
        quoted = json.dumps(odd[:200]) + "..."
        self.assertIn("cfg [%s], 1 source file" % quoted, out)
        self.assertIn("    %s (module %s)\n    %s (included)\n" % (quoted, quoted, quoted), out)
        self.assertTrue(quoted.isascii() and quoted.isprintable())
        self.assertEqual(self.selection()["entries"]["without_tests"]["cfg"], [odd])  # whole for tools

    def test_paths_and_conditions_are_those_that_the_compiler_wrote_in_its_order_and_each_entry_counts(self):
        path = "/t/prove/in/app/src/x.rs"
        files = [{"path": path, "module": name} for name in ("app::b", "app::a")]
        self.exec.crate_lines = lambda crate, tests: [crate_line(
            crate, tests, cfg=["unix", "b", "a"], files=files, included_files=[path] * 3)]
        self.verdict()
        self.assertTrue(self.lines()[0].endswith('cfg ["unix", "b", "a"], 2 source files, 3 included files'))
        self.assertIn('    "%s" (module "app::b")\n    "%s" (module "app::a")\n    "%s" (included)\n' % (path, path, path),
                      self.status())
        self.assertEqual(self.selection()["entries"]["without_tests"]["files"], files)

    def test_no_word_of_ours_says_that_something_was_shown(self):
        self.verdict()
        found = "\n".join(self.lines() + [cargo_rattle._SELECTION_SAYS, *(
            text for words in cargo_rattle._LISTING_WHY.values() for text in words.values())])
        self.assertNotRegex(found, r"\b(proved|verified|covered)\b")


class Taken(KeptBase):
    def test_a_crate_that_was_taken_has_no_list_and_says_so(self):
        pkg = self.project()
        self.keep(pkg)
        self.exec.crate_lines = lambda crate, tests: [crate_line(crate, tests)]
        self.take(pkg)
        crates = self.record(pkg)["listings"]["crates"]
        self.assertEqual(crates["low"], {"without_tests": TAKEN, "with_tests": TAKEN})
        self.assertEqual(crates["app"], {"without_tests": entry(), "with_tests": entry(tests=True)})
        code, out, err = run_cargo_rattle("status", "--manifest-path", str(pkg / "Rattle.json"),
                                          "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        for word in ("without", "with"):
            self.assertEqual(out.count("  selection %s its tests not listed: the crate's results were taken from a folder "
                                       "of kept results, and no listing ran\n" % word), 2)


class Controls(SelectionBase):
    """Each plants a fault in the check itself, and shows that the test above it would then fail."""

    def test_without_the_table_of_pairs_two_entries_that_no_run_leaves_would_be_shown(self):
        self.verdict()
        self.put_entries({"without_tests": entry(), "with_tests": NOT_RUN})
        with mock.patch.object(cargo_rattle, "_run_leaves", lambda *_: True):
            self.assertEqual(self.states()["without_tests"], "listed")

    def test_without_the_check_of_the_line_another_target_would_be_shown(self):
        self.exec.crate_lines = lambda crate, tests: [crate_line(crate, tests, target="x86_64-windows")]
        with mock.patch.object(cargo_rattle, "_listed_problem", lambda *_: None):
            self.verdict()
            self.assertIn('target "x86_64-windows"', self.status())

    def test_without_the_bound_a_large_list_would_cost_the_verdict(self):
        self.verdict()  # its record is one byte over what `status` reads, and was not measured
        real, most = cargo_rattle._load_record, self.stored().stat().st_size - 1

        def bounded(project, target):
            with mock.patch.object(cargo_rattle, "_PROVE_KIT_TEXT", most):
                return real(project, target)
        with mock.patch.object(cargo_rattle, "_load_record", bounded):
            self.assertEqual(self.report()["crates"][0]["state"], "unproved")

    def test_with_an_answer_of_its_own_an_edited_crate_would_read_as_listed(self):
        self.verdict()
        self.edit("src/low.rt", "pub fn h() {}\n")
        real = cargo_rattle._selection_of
        with mock.patch.object(cargo_rattle, "_selection_of", lambda r, why, name, _, no: real(r, why, name, True, no)):
            self.assertEqual(self.states(), dict.fromkeys(SLOTS, "listed"))


@REAL
class RealSelection(unittest.TestCase):
    """The real compiler and its proof kit: the files of one target, and two bodies in one file."""

    PLATFORM = {"src/lib.rs": "mod plat;\n#[cfg(windows)]\nmod w;\n#[cfg(unix)]\nmod u;\n",
                "src/plat.rt": "pub fn id() -> u32 { 1 }\n", "src/plat.windows.rt": "pub fn id() -> u32 { 2 }\n",
                "src/w.rs": "pub fn only_windows() -> u32 { 3 }\n", "src/u.rs": "pub fn only_unix() -> u32 { 4 }\n"}
    ONE_FILE = {"src/lib.rs": "#[cfg(windows)]\npub fn value() -> u32 { 20 }\n#[cfg(unix)]\npub fn value() -> u32 { 10 }\n"}

    def test_status_shows_the_files_that_the_compiler_listed(self):
        for sources, wanted in ((self.PLATFORM, ["lib.rs", "plat.rt", "u.rs"]), (self.ONE_FILE, ["lib.rs"])):
            with self.subTest(wanted), tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as home:
                folder = Path(work)
                write_package(folder, {"mini": {"path": ".", "deps": ["std"]}}, {**sources, "proofs/Lib.antt": TACTIC})
                real, lists = cargo_rattle._contract_lines, []

                def read(text):
                    lists.append(real(text))
                    return lists[-1]
                with mock.patch.dict(os.environ, {"CARGO_RATTLE_HOME": home}), _cwd(folder), \
                        mock.patch.object(cargo_rattle, "_contract_lines", read):
                    code, _, err = run_cargo_rattle("prove", "--compiler", os.environ["RATTLE_COMPILER"])
                    self.assertEqual(code, 0, err)
                    code, out, err = run_cargo_rattle("status", "--json", "--compiler", os.environ["RATTLE_COMPILER"])
                    self.assertEqual(code, 0, err)
                entries = json.loads(out)["crates"][0]["selection"]["entries"]
                self.assertEqual(list(entries), list(SLOTS))
                for found, listed in zip(entries.values(), lists):
                    self.assertEqual(found["state"], "earlier")
                    self.assertEqual([Path(f["path"]).name for f in found["files"]], wanted)
                    self.assertEqual(found["cfg"], listed[0].get("cfg"))  # null from a compiler without the key


if __name__ == "__main__":
    unittest.main()
