# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for what the record of a proof keeps of the selection: the target, the conditions of `cfg` and the files that the
compiler listed of each crate (`contract-list`, which `prove` runs).

The record is written by `prove` itself, with a stand-in compiler. What it lists for the program below is what real
compilers write for it (see `crate_line`).

Run: python3 -m unittest test_status_selection -v
"""

import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from test_build import write
from test_cargo_rattle import cargo_rattle
import test_status
from test_prove import ProveBase
from test_prove_kept import KeptBase
from test_status import Writer, write_package

SOURCES = {"src/main.rt": "#[total]\nfn main() {}\nmod low;\n#[cfg(test)]\nmod tests;\n",
           "src/low.rt": "pub fn g() {}\n", "src/tests.rt": "#[test]\nfn t() {}\n"}
CFG = ["debug_assertions", 'panic="abort"', 'target_abi=""', 'target_arch="x86_64"', 'target_endian="little"',
       'target_env=""', 'target_family="unix"', 'target_has_atomic="16"', 'target_has_atomic="32"',
       'target_has_atomic="64"', 'target_has_atomic="8"', 'target_has_atomic="ptr"', 'target_os="linux"',
       'target_pointer_width="64"', 'target_vendor="unknown"', "unix"]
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
        self.assertEqual(self.prove(self.dir, "-p", "dep")[0], 0)
        self.assertEqual(sorted(self.kept("dep")), sorted(SLOTS))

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
                self.assertEqual(len(self.exec.lists), 2)

    def test_a_refused_proof_leaves_no_record_and_no_selection(self):
        self.verdict()
        self.exec.fail_on = "verdict"
        self.assertNotEqual(self.prove(self.dir)[0], 0)
        self.assertFalse(self.stored().exists())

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
        whole = self.stored().stat().st_size  # what `status` reads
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
                self.assertEqual(self.report()["crates"][0]["state"], "proved")


class Taken(KeptBase):
    def test_a_crate_that_was_taken_has_no_list_and_says_so(self):
        pkg = self.project()
        self.keep(pkg)
        self.exec.crate_lines = lambda crate, tests: [crate_line(crate, tests)]
        self.take(pkg)
        crates = self.record(pkg)["listings"]["crates"]
        self.assertEqual(crates["low"], {"without_tests": TAKEN, "with_tests": TAKEN})
        self.assertEqual(crates["app"], {"without_tests": entry(), "with_tests": entry(tests=True)})


if __name__ == "__main__":
    unittest.main()
