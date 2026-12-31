# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for where `cargo rattle status` says that a proved body is: only where each fact that it needs is there.

Run: python3 -m unittest test_status_bodies -v
"""

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_status_selection
from test_cargo_rattle import cargo_rattle
from test_status import write_package
from test_status_selection import SOURCES, crate_line

IN = "target/prove/in/app/"
TEXT = '#[cfg(windows)]\npub fn v() -> u32 {\n    20\n}\n\n#[cfg(unix)]\npub fn v() -> u32 {\n    10\n}\n'
SUM = hashlib.sha256(TEXT.encode()).hexdigest()
LINES = [{"reason": "crate"}, {"reason": "source", "path": IN + "src/lib.rs", "sha256": SUM},
         {"reason": "function", "path": "app::v", "implementation": "written", "from_macro": False, "asm": False,
          "at": {"file": IN + "src/lib.rs", "line": 7, "end_line": 9}}]
THEOREM, TYPING = "a" * 64, "b" * 64
READ = [LINES[1] | {"kind": "module"}, {"reason": "source", "kind": "antt", "path": IN + "specs/Lib.antt", "sha256": "c" * 64},
        {"reason": "mir-item", "kind": "function", "path": "app::v"}, {"reason": "mir-items"},
        {"reason": "left-out", "functions": [], "declarations": [], "only": [], "unproved_modules": []}]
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
                       "bodies": {"format": 1, "crates": {"app": self.entry(LINES)}, "handed": {"prog": {"app": TYPING}}}}

    def entry(self, lines, read=READ, typing=THEOREM):
        entry = cargo_rattle._bodies_of(lines, IN)
        return dict(entry, proof=cargo_rattle._proof_of(entry, read, [{"reason": "read", "sha256": typing}], IN, THEOREM, TYPING))

    def found(self, record=None, counting=("prog",), theorem=SAME):
        found = cargo_rattle._placed_bodies(record or self.record, "app", self.folder, list(counting), theorem)
        return found, "\n".join(cargo_rattle._placed_lines(found))

    def test_a_body_is_placed_where_every_fact_is_there(self):
        found, text = self.found()
        self.assertEqual(found, {"placed": [{"function": "app::v", "file": "src/lib.rs", "line": 7, "end_line": 9,
                                              "asm": False}], "others": 0})
        self.assertIn('the body proved of "app::v" is lines 7 to 9 of', text)
        self.assertNotIn("asm fn", text)

    def test_the_body_of_an_asm_fn_is_only_its_reference(self):
        crates = self.record["bodies"]["crates"]
        crates["app"] = self.entry(LINES[:2] + [dict(LINES[2], asm=True)])
        found, text = self.found()
        self.assertIs(found["placed"][0]["asm"], True)
        self.assertIn('the reference body of "app::v" is lines 7 to 9 of "src/lib.rs"; other code runs', text)
        self.assertNotIn("the body proved", text)

    def test_a_list_or_a_record_that_does_not_say_asm_is_unknown(self):
        said = {k: v for k, v in LINES[2].items() if k != "asm"}
        for entry in (self.entry(LINES[:2] + [said]), self.entry(LINES[:2] + [dict(said, asm=1)]),
                      {k: v for k, v in self.entry(LINES).items() if k != "asm"}):  # an older record
            self.record["bodies"]["crates"]["app"] = entry
            found, text = self.found()
            self.assertIsNone(found["placed"][0]["asm"])
            self.assertIn("so that other code runs, is unknown", text)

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
            (without(lambda r: r["bodies"]["crates"]["app"].pop("proof")), "no-proof-list"),  # an older record
            (without(lambda r: r["bodies"]["crates"]["app"].update(proof=None)), "no-proof-list"),
            (without(lambda r: r["bodies"].pop("handed")), "no-proof-list"),
            (without(lambda r: r["bodies"]["crates"]["app"]["proof"]["files"].update({"src/lib.rs": "0" * 64})), "other-bytes"),
            (without(lambda r: r["bodies"]["crates"]["app"]["proof"]["files"].update({"src/more.rs": SUM})), "other-bytes"),
            (without(lambda r: r["bodies"]["handed"]["prog"].update(app=THEOREM)), "other-theorem"),
            (without(lambda r: r["bodies"]["handed"].clear()), "other-theorem"),
            (without(lambda r: r["bodies"]["crates"].update(app=self.entry(LINES, typing="d" * 64))), "other-theorem"),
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

    def test_a_body_that_the_theorem_leaves_out_or_has_no_item_of_is_not_placed(self):
        # `--unproved-module` leaves `app::v` out, and the theorem's step passes and still names it
        out = [dict(it, functions=["app::v"], unproved_modules=["shared"]) if it["reason"] == "left-out" else it for it in READ]
        gone = [it for it in READ if it["reason"] != "mir-item"]
        twice = READ + [READ[2]]
        for read in (out, gone, twice):
            self.record["bodies"]["crates"]["app"] = self.entry(LINES, read)
            found, text = self.found()
            self.assertEqual((found["placed"], found["others"]), ([], 1))
            self.assertNotIn("the body proved", text)
        self.record["bodies"]["crates"]["app"] = self.entry(LINES, [it for it in READ if it["reason"] != "left-out"])
        self.assertEqual(self.found()[0]["why"], "no-proof-list")  # an older compiler doesn't say what it leaves out

    def test_a_step_s_list_has_to_be_whole_and_about_the_file_that_the_step_made(self):
        path = self.folder / "app.theorem.hashes"
        last = {"reason": "theorem", "crate": "app", "lines": len(READ), "output": {"bytes": 1, "sha256": THEOREM}}

        def read(lines, output=THEOREM):
            path.write_text("".join(json.dumps(dict(it, version=1)) + "\n" for it in lines), encoding="utf-8")
            found = cargo_rattle._step_list(path, "theorem", "app", output)
            return found and len(found)
        self.assertEqual(read(READ + [last]), len(READ))
        for lines in (READ, READ[1:] + [last], [], READ + [dict(last, crate="b")], READ + [dict(last, reason="typing")]):
            self.assertIsNone(read(lines))
        self.assertIsNone(read(READ + [last], TYPING))
        path.write_text("{", encoding="utf-8")
        self.assertIsNone(cargo_rattle._step_list(path, "theorem", "app", THEOREM))
        path.unlink()
        self.assertIsNone(cargo_rattle._step_list(path, "theorem", "app", THEOREM))

    def test_a_body_of_a_crate_that_is_split_is_named_by_the_proof(self):
        # A crate of some hundred functions is proved in pieces, and its root module only re-exports their names. The
        # record's list is made with `pieces=True`: without it the list is empty, and no body of the crate is placed.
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


class Hashing(test_status_selection.Lister):
    """The stand-in, whose `contract-list` names the hash of each file, and whose proof steps write `--hash-output`."""

    def __init__(self):
        super().__init__()
        self.knows, self.change = True, lambda step, lines: lines  # `knows`: whether the listing has lines `source`
        self.crate_lines = lambda crate, tests: [crate_line(crate, tests)] + (self.sources(crate) if self.knows else []) + [
            {"reason": "selection", "version": 1, "crate": crate}, dict(
                LINES[2], version=1, path=crate + "::low::g", at={"file": self.inside(crate) + "src/low.rt", "line": 1, "end_line": 1})]

    @staticmethod
    def inside(crate):
        return "target/prove/in/%s/" % crate

    def sources(self, crate):
        return [{"reason": "source", "version": 1, "kind": "module", "path": self.inside(crate) + name,
                 "sha256": hashlib.sha256(SOURCES[name].encode()).hexdigest()} for name in ("src/main.rt", "src/low.rt")]

    def __call__(self, command, cwd, env, what):
        result = super().__call__(command, cwd, env, what)
        if "--hash-output" in command:
            step, crate = command[1], command[command.index("--crate-name") + 1]
            made = Path(cwd, command[command.index("--output") + 1]).read_bytes()
            lines = self.change(step, self.sources(crate) + [
                {"reason": "mir-item", "kind": "function", "path": crate + "::low::g"}, READ[4]] if step == "theorem" else [
                {"reason": "read", "sha256": hashlib.sha256(Path(cwd, command[-1]).read_bytes()).hexdigest()}])
            lines = lines + [{"reason": step, "crate": crate, "lines": len(lines),
                              "output": {"bytes": len(made), "sha256": hashlib.sha256(made).hexdigest()}}]
            Path(cwd, command[command.index("--hash-output") + 1]).write_text(
                "".join(json.dumps(dict(it, version=1)) + "\n" for it in lines), encoding="utf-8")
        return result


class InAProof(test_status_selection.SelectionBase):
    """What `prove` asks of the steps and keeps, with the stand-in."""

    def setUp(self):
        super().setUp()
        self.exec = Hashing()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)

    def kept(self, crate="app"):
        return self.stored_record()["bodies"]["crates"][crate].get("proof")

    def asked(self):
        return [c[1] for c, _ in self.exec.calls if "--hash-output" in c]

    def test_the_proof_steps_are_asked_and_what_they_say_is_kept(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}, "sift": {"path": "sift", "deps": ["std"]}},
                      {"sift/src/lib.rt": SOURCES["src/main.rt"], "sift/src/low.rt": SOURCES["src/low.rt"]})
        self.verdict()
        self.assertEqual(sorted(self.asked()), ["theorem", "theorem", "typing"])  # not the proofs with the tests
        out = hashlib.sha256(b"out").hexdigest()
        kept = self.kept()
        self.assertEqual((kept["theorem"], kept["typing"], kept["proved"]), (out, None, ["app::low::g"]))
        self.assertEqual(self.kept("sift")["typing"], [out, out])
        self.assertEqual(kept["files"]["src/low.rt"], hashlib.sha256(SOURCES["src/low.rt"].encode()).hexdigest())
        self.assertEqual(self.stored_record()["bodies"]["handed"], {"app": {"app": out}})
        self.assertEqual(list((self.dir / "target/prove").rglob("*.hashes")), [])

    def test_a_list_that_cannot_be_used_costs_no_verdict(self):
        for change in (lambda step, lines: lines[:-1], lambda step, lines: [{"reason": "mir-item"}]):
            self.exec.change = change
            self.verdict()
            self.assertIsNone(self.kept())

    def test_a_compiler_whose_listing_names_no_hashes_is_not_asked(self):
        self.exec.knows = False
        self.verdict()
        self.assertEqual(self.asked(), [])
        self.assertEqual(self.stored_record()["bodies"] if "bodies" in self.stored_record() else None, None)


if __name__ == "__main__":
    unittest.main()
