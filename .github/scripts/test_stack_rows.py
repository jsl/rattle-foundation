# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Each planted bug of stack/controls.py still finds its text and names a test that exists (stack_rows.py)."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

import stack_rows

STACK = Path(__file__).resolve().parents[2] / "stack"


class TheList(unittest.TestCase):
    def test_every_planted_bug_of_the_stack_fits_the_tree(self):
        if not (STACK / "http").is_dir():
            self.skipTest("a copy without the crates (tools/ci/controls.py); CI runs this on the checkout")
        spec = importlib.util.spec_from_file_location("stack_controls_rows", STACK / "controls.py")
        controls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(controls)
        self.assertTrue(controls.CONTROLS)
        self.assertEqual(stack_rows.stale(controls.CONTROLS, STACK), [],
                         "repair these rows of stack/controls.py together with the change")


class WhatIsNamed(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.stack = Path(folder.name)
        (self.stack / "a" / "src").mkdir(parents=True)
        (self.stack / "a" / "src" / "lib.rs").write_text("let one = 1;\nlet two = 2;\nlet two = 2;\nfn it_counts() {}\n")
        (self.stack / "a" / "src" / "more.rt").write_text("fn it_adds() {}\n")

    def stale(self, old="let one", named="it_counts", path="a/src/lib.rs"):
        return stack_rows.stale([("a", path, old, "", named)], self.stack)

    def test_a_row_that_fits_is_not_named(self):
        for named in ("it_counts", "it_adds", "keys::it_counts", ("it_counts", "?it_adds")):
            self.assertEqual(self.stale(named=named), [], named)

    def test_a_text_that_is_there_twice_is_named(self):
        self.assertIn("2 times", "".join(self.stale(old="let two")))

    def test_a_text_that_is_gone_is_named(self):
        self.assertIn("0 times", "".join(self.stale(old="let three")))

    def test_a_file_that_is_gone_is_named(self):
        self.assertIn("is gone", "".join(self.stale(path="a/src/old.rs")))

    def test_a_test_that_is_not_in_the_crate_is_named(self):
        for named in ("it_subtracts", "?it_subtracts", ("it_counts", "it_subtracts")):
            self.assertEqual(len(self.stale(named=named)), 1, named)

    def test_a_name_with_its_module_of_tests_is_named(self):
        self.assertIn("without its module of tests", "".join(self.stale(named="tests::it_counts")))


if __name__ == "__main__":
    unittest.main()
