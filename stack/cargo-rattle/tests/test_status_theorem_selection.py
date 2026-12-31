# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for what `cargo rattle status` says of the selection that a theorem names: the file that a verdict writes beside
itself, as `prove` keeps it, and how the line of a theorem is compared with that of the listing.

Run: python3 -m unittest test_status_theorem_selection -v
"""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import cargo_rattle

FILES = [{"path": "target/prove/in/app/src/lib.rt", "module": "app"}]


def line(crate="app", **other):
    keys = {"reason": "selection", "version": 1, "crate": crate, "target": "x86_64-linux", "tests": False,
            "cfg": ["unix"], "files": FILES, "left_out": [], "options": {"edition": 2024}, "interfaces": []}
    return json.dumps(dict(keys, **other), separators=(",", ":"))


def verdict(theorems, **other):
    return json.dumps(dict({"reason": "verdict", "version": 1, "crate": "prog", "theorems": theorems, "one_target": True,
                            "dependents_agree": True}, **other), separators=(",", ":"))


def record(theorem=None, listed=None, entry=None, **says):
    """A record of one program `prog` over `app`."""
    listing = {"state": "listed", "target": "x86_64-linux", "tests": False, "cfg": ["unix"], "files": FILES,
               "included_files": []}
    entry = entry or {"state": "read", "verdict": verdict(3, **says), "kit": 1,
                      "lines": {"app": theorem or line(), "prog": line("prog")}}
    return {"programs": {"prog": {"crates": ["app", "prog"]}},
            "listings": {"format": 1, "crates": {"app": {"without_tests": listing}}},
            "selections": {"format": 1, "listed": {"app": listed or line()}, "programs": {"prog": entry}}}


class Beside(unittest.TestCase):
    """`_selections_beside`: the file as it is read."""

    def read(self, text, order=("core", "app", "prog")):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "prog.verdict.selections"
            if text is not None:
                path.write_bytes(text if isinstance(text, bytes) else text.encode())
            return cargo_rattle._selections_beside(path, list(order), {"app": 0, "prog": 0})

    whole = "\n".join([verdict(3), line("core"), line("app"), line("prog")]) + "\n"

    def test_the_lines_of_the_projects_crates_are_kept_as_they_are(self):
        self.assertEqual(self.read(self.whole), {"state": "read", "verdict": verdict(3), "kit": 1,
                                                 "lines": {"app": line("app"), "prog": line("prog")}})

    def test_no_file_is_a_compiler_that_names_none(self):
        self.assertEqual(self.read(None), {"state": "no-statement"})

    def test_a_file_that_is_cut_doubled_or_of_other_crates_is_not_used(self):
        for text, why in ((self.whole[:-1], "cut-short"), ("", "cut-short"), (self.whole.rsplit("\n", 2)[0] + "\n", "cut-short"),
                          (self.whole + line("prog") + "\n", "cut-short"), (self.whole * 2, "cut-short"),
                          (self.whole.replace(line("core"), line("app")), "other-crates"),
                          (self.whole.replace('"theorems":3', '"theorems":4'), "cut-short"),
                          (b"\xff\n", "unreadable"), ("[]\n", "unreadable"), ("{\n", "unreadable")):
            self.assertEqual(self.read(text), {"state": "unusable", "why": why}, text)

    def test_a_link_is_not_followed(self):
        with tempfile.TemporaryDirectory() as folder:
            real, link = Path(folder) / "real", Path(folder) / "link"
            real.write_text(self.whole)
            os.symlink(real, link)
            self.assertEqual(cargo_rattle._selections_beside(link, ["core", "app", "prog"], {})["state"], "unusable")


class States(unittest.TestCase):
    """`_theorem_selections`: the word for each case."""

    def one(self, kept, counting=("prog",)):
        entry = kept["listings"]["crates"]["app"]["without_tests"]
        found = cargo_rattle._theorem_selections(kept, "app", counting, entry)
        self.assertEqual(len(found), 1)
        return found[0], "\n".join(cargo_rattle._theorem_selection_lines(found))

    def test_same_only_under_a_verdict_that_counts(self):
        self.assertEqual(self.one(record())[0]["state"], "same")
        self.assertEqual(self.one(record(), counting=())[0]["state"], "earlier")

    def test_a_difference_names_the_first_key_and_both_values(self):
        entry, text = self.one(record(theorem=line(options={"edition": 2021})))
        self.assertEqual((entry["state"], entry["key"]), ("differs", "options"))
        self.assertIn("2021", text)
        self.assertIn("2024", text)
        # one that no key shows is still no `same`: the texts are compared, and not what they say
        entry, text = self.one(record(theorem=line().replace('"version":1', '"version": 1')))
        self.assertEqual((entry["state"], entry["key"]), ("differs", None))

    def test_a_target_is_a_name(self):
        kept = record(theorem=line(target="moon"), listed=line(target="moon"))
        kept["listings"]["crates"]["app"]["without_tests"]["target"] = "moon"
        self.assertEqual(self.one(kept)[0]["state"], "same")

    def test_what_is_not_compared(self):
        for change, why in ((lambda r: r.pop("selections"), "no-selections"),
                            (lambda r: r["selections"].update(format=2), "unreadable"),
                            (lambda r: r["selections"]["programs"]["prog"].update(lines=[]), "unreadable"),
                            (lambda r: r.update(taken=["app"]), "taken"),
                            (lambda r: r["selections"].update(programs={}), "alone"),
                            (lambda r: r["selections"]["listed"].update(app=None), "no-listing"),
                            (lambda r: r["listings"]["crates"]["app"]["without_tests"].update(cfg=[]), "listing"),
                            (lambda r: r["listings"]["crates"]["app"].update(
                                without_tests={"state": "failed", "why": "refused"}), "listing")):
            kept = copy.deepcopy(record())
            change(kept)
            entry, text = self.one(kept)
            self.assertEqual((entry["state"], entry["why"]), ("not-compared", why))
            self.assertTrue(text)
        self.assertEqual(cargo_rattle._theorem_selections(None, "app", (), None), [])

    def test_a_verdict_with_no_file_and_one_that_cannot_be_used(self):
        self.assertIn("names no selection", self.one(record(entry={"state": "no-statement"}))[1])
        self.assertIn("cut-short", self.one(record(entry={"state": "unusable", "why": "cut-short"}))[1])

    def test_a_disagreement_is_said_and_changes_no_state(self):
        entry, text = self.one(record(dependents_agree=False))
        self.assertEqual((entry["state"], entry["disagree"]), ("same", ["dependents_agree"]))
        self.assertIn("different interfaces", text)

    def test_an_interface_that_its_owner_does_not_give_is_said(self):
        entry, text = self.one(record(owners_agree=False))
        self.assertEqual((entry["state"], entry["disagree"]), ("same", ["owners_agree"]))
        self.assertIn("than that crate's own theorem gives", text)
        for known in ({}, {"owners_agree": None}, {"owners_agree": True}):  # an older compiler has no such key
            entry, text = self.one(record(**known))
            self.assertEqual(entry["disagree"], [])
            self.assertNotIn("own theorem gives", text)

    def test_words_that_no_line_may_have(self):
        for kept in (record(), record(theorem=line(target="moon")), record(one_target=False)):
            for word in ("same program", "same code", "unchanged", "contents", "proved", "verified", "covered"):
                self.assertNotIn(word, self.one(kept)[1])


if __name__ == "__main__":
    unittest.main()
