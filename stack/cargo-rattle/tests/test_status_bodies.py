# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for where `cargo rattle status` says that a proved body is: only where each fact that it needs is there.

Run: python3 -m unittest test_status_bodies -v
"""

import copy
import hashlib
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import cargo_rattle

IN = "target/prove/in/app/"
TEXT = '#[cfg(windows)]\npub fn v() -> u32 {\n    20\n}\n\n#[cfg(unix)]\npub fn v() -> u32 {\n    10\n}\n'
SUM = hashlib.sha256(TEXT.encode()).hexdigest()
LINES = [{"reason": "crate"}, {"reason": "source", "path": IN + "src/lib.rs", "sha256": SUM},
         {"reason": "function", "path": "app::v", "implementation": "written", "from_macro": False,
          "at": {"file": IN + "src/lib.rs", "line": 7, "end_line": 9}}]
SAME = [{"program": "prog", "state": "same"}]


class Bodies(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "src").mkdir()
        self.file = self.folder / "src/lib.rs"
        self.file.write_text(TEXT, encoding="utf-8")
        self.record = {"programs": {"prog": {"files": {"app:src/lib.rs": SUM}, "named": {"app": ["v"]}}},
                       "bodies": {"format": 1, "crates": {"app": cargo_rattle._bodies_of(LINES, IN)}}}

    def found(self, record=None, counting=("prog",), theorem=SAME):
        found = cargo_rattle._placed_bodies(record or self.record, "app", self.folder, list(counting), theorem)
        return found, "\n".join(cargo_rattle._placed_lines(found))

    def test_a_body_is_placed_where_every_fact_is_there(self):
        found, text = self.found()
        self.assertEqual(found, {"placed": [{"function": "app::v", "file": "src/lib.rs", "line": 7, "end_line": 9}], "others": 0})
        self.assertIn("lines 7 to 9 of", text)

    def test_each_missing_fact_is_named_and_places_nothing(self):
        def without(change):
            record = copy.deepcopy(self.record)
            change(record)
            return self.found(record)
        cases = [
            (self.found(theorem=[{"program": "prog", "state": "differs"}]), "selection"),
            (self.found(theorem=[]), "selection"),
            (self.found(counting=()), "no-verdict"),
            (self.found(counting=("other", "prog")), "selection"),
            (without(lambda r: r.pop("bodies")), "no-hashes"),
            (without(lambda r: r["bodies"].update(format=2)), "no-hashes"),
            (without(lambda r: r["bodies"].update(crates=[])), "no-hashes"),
            (without(lambda r: r["bodies"]["crates"]["app"].update(bodies=[["app::v"]])), "no-hashes"),
            (without(lambda r: r["programs"]["prog"]["files"].clear()), "not-recorded"),
            (without(lambda r: r["programs"]["prog"]["files"].update({"app:src/lib.rs": "0" * 64})), "other-bytes"),
        ]
        for (found, text), why in cases:
            self.assertEqual((found["placed"], found["why"]), (None, why))
            self.assertIn("is unknown: ", text)
            self.assertNotIn("lines 7", text)

    def test_equal_code_in_other_words_is_another_file(self):
        # `0xa` for `10` gives the same MIR, at the same place, under the same selection
        self.file.write_text(TEXT.replace("10", "0xa"), encoding="utf-8")
        self.assertEqual(self.found()[0]["why"], "edited")
        self.file.unlink()
        self.assertEqual(self.found()[0]["why"], "edited")

    def test_a_body_that_the_proof_does_not_name_is_counted_and_not_placed(self):
        for named in (None, {}, {"app": ["w"]}):
            self.record["programs"]["prog"]["named"] = named
            found, text = self.found()
            self.assertEqual((found["placed"], found["others"]), ([], 1))
            self.assertIn("1 more bodies", text)

    def test_a_body_of_a_crate_that_is_split_is_named_by_the_proof(self):
        # A crate of some hundred functions is proved in pieces, and its root module only re-exports their names. The
        # record's list is made with `pieces=True`: without it the list is empty, and no body of the crate is placed.
        import json
        theorem = self.folder / "app.theorem"
        root = cargo_rattle._exports_of(theorem)
        root.parent.mkdir(parents=True, exist_ok=True)
        own = root.stem + ".piece'"
        root.write_bytes(b"--@ interface " + json.dumps({"exports": [], "uses": [
            {"spelling": "v", "pub": True, "of": own + "0.v"}]}).encode() + b"\n")
        self.assertEqual(cargo_rattle._named_functions(theorem), [])
        named = cargo_rattle._named_functions(theorem, pieces=True)
        self.assertEqual(named, ["v"])
        self.record["programs"]["prog"]["named"] = {"app": named}
        self.assertEqual(len(self.found()[0]["placed"]), 1)
        self.record["programs"]["prog"]["named"] = {"app": cargo_rattle._named_functions(theorem)}
        self.assertEqual((self.found()[0]["placed"], self.found()[0]["others"]), ([], 1))
        # the one place that writes the record's list asks for the pieces
        self.assertIn('_named_functions(self.items[c]["pc"].theorem, pieces=True)',
                      Path(cargo_rattle.__file__).read_text(encoding="utf-8"))

    def test_a_list_without_hashes_or_with_an_odd_line_gives_no_entry(self):
        self.assertIsNone(cargo_rattle._bodies_of([it for it in LINES if it["reason"] != "source"], IN))
        for number, change in ((1, {"path": "elsewhere/lib.rs"}), (1, {"sha256": "12"}), (1, {"path": IN + "src/other.rs"}),
                               (2, {"at": {"file": IN + "src/w.rs", "line": 1, "end_line": 1}}), (2, {"at": None})):
            lines = copy.deepcopy(LINES)
            lines[number].update(change)
            self.assertIsNone(cargo_rattle._bodies_of(lines, IN), change)

    def test_a_hash_of_a_file_elsewhere_or_no_hash_at_all_gives_no_entry(self):
        other = {"reason": "source", "path": "elsewhere/of/another/crate/lib.rs", "sha256": SUM}
        self.assertIsNone(cargo_rattle._bodies_of([*LINES, other], IN))
        self.assertIsNone(cargo_rattle._bodies_of(LINES[:1], IN))

    def test_what_a_macro_or_the_compiler_wrote_has_no_place(self):
        for change in ({"from_macro": True}, {"implementation": "foreign"}):
            lines = copy.deepcopy(LINES)
            lines[2].update(change)
            self.assertEqual(cargo_rattle._bodies_of(lines, IN)["bodies"], [])


if __name__ == "__main__":
    unittest.main()
