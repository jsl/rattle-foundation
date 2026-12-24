# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for the places that `cargo rattle` reads from: all of them are this project's own or
GitHub's, none belongs to another project, and a person who has no package index yet is told
so in one sentence. No test opens a connection.

Run: python3 -m unittest discover -s tests -v
"""

import json
import re
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import test_publish
from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_update import FakeIndex
from test_vendor import make_archive, write_program

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
# The domain and the index repository of the project this one was forked from. Our defaults
# must not name them; this file may.
OLD_ORG = "openrattleorg"
OLD_HOST = "openrattle.org"
OLD_ARCHIVE = "https://archives.openrattle.org/sha256/ab/%s.zip" % ("ab" * 32)


def files_of_the_tool():
    for path in sorted(TOOL.rglob("*")):
        if path.is_file() and path != Path(__file__).resolve() and "__pycache__" not in path.parts:
            yield path


class OurOwnPlaces(unittest.TestCase):
    def test_the_defaults_are_ours(self):
        self.assertEqual(cargo_rattle.INDEX, "https://raw.githubusercontent.com/"
                         "rattle-foundation/crates-index/main/")
        self.assertEqual(cargo_rattle.INDEX_REPO, "rattle-foundation/crates-index")
        self.assertEqual(cargo_rattle.RELEASES,
                         "https://github.com/rattle-foundation/rattle/releases")

    def test_no_address_of_another_project_is_a_default_anywhere_in_cargo_rattle(self):
        """The tool, its tests, its README and its guide: no domain, index repository or
        organization of the project this one was forked from. (Issue numbers in a note of
        history, in tests/resolver.md, may link to it; nothing is fetched from there.)"""
        found = []
        for path in files_of_the_tool():
            text = path.read_bytes().decode("utf-8", "replace").lower()
            strict = path.name != "resolver.md"
            for number, line in enumerate(text.split("\n"), 1):
                if OLD_HOST in line or "%s/crates-index" % OLD_ORG in line \
                        or (strict and OLD_ORG in line):
                    found.append("%s:%d" % (path.relative_to(TOOL), number))
        self.assertEqual(found, [])

    def test_every_default_in_the_script_names_only_our_places_or_github(self):
        """Every https:// address in the script is GitHub's, the standard's, an example, or
        a name like `you`: not a host that someone else could hand out."""
        text = (TOOL / "cargo-rattle").read_text(encoding="utf-8")
        hosts = set(re.findall(r"https://([A-Za-z0-9.-]+)", text))
        allowed = {"github.com", "raw.githubusercontent.com", "example.org", "index.example.org",
                   "rattle-foundation.github.io"}  # the last is the project's own page, where the installer is
        # maraca.dev (and any other address of KNOWN_INDEXES) is an index that somebody else runs. It
        # is only ever used when a person names it (test_known_indexes.py): no command has it for a default.
        allowed |= {urllib.parse.urlsplit(address).hostname
                    for _name, address, _who in cargo_rattle.KNOWN_INDEXES}
        self.assertEqual({h for h in hosts if h not in allowed and "." in h}, set(), hosts)


class ReleaseTexts(unittest.TestCase):
    """What goes into the downloadable packages (the READMEs, the text of BUILD-INFO.md and the scripts that make
    them) points to this project, not to the one it was forked from. `LICENSE` and `NOTICE` keep their lines."""

    def test_no_release_text_names_the_organization_or_the_domain_of_another_project(self):
        folder = TOOL.parents[1] / "rattle" / "bootstrap"
        if not folder.is_dir():
            self.skipTest("a copy of stack/cargo-rattle alone")
        found = []
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or "image" in path.relative_to(folder).parts[:1]:
                continue
            text = path.read_bytes().decode("utf-8", "replace").lower()
            for number, line in enumerate(text.split("\n"), 1):
                if OLD_ORG in line or OLD_HOST in line:
                    found.append("%s:%d" % (path.relative_to(folder).as_posix(), number))
        self.assertEqual(found, [])


class NoIndexYet(test_publish.Case):
    """The index repository does not exist: its config.json is a 404."""

    SENTENCE = "runs no package index of its own yet"

    def setUp(self):
        super().setUp()
        self.asked = []
        self.network_error = None

        def fake(url, most, missing_ok=False):
            self.asked.append(url)
            if self.network_error:
                raise cargo_rattle.Refusal("dl-unreachable", "%s could not be read: %s"
                                           % (url, self.network_error))
            if url.startswith(cargo_rattle.INDEX):
                return None
            return self.served[url]

        cargo_rattle.fetch = fake

    def run_here(self, *argv):
        with _cwd(self.root):
            return run_cargo_rattle(*argv)

    def check(self, result):
        status, out, err = result
        self.assertEqual(status, 1, out + err)
        self.assertIn(self.SENTENCE, err)
        self.assertIn("add --path DIR", err)  # what works instead
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)  # one sentence, one line
        self.assertEqual(self.asked[-1], cargo_rattle.INDEX + "config.json")

    def test_publish(self):
        folder = self.package()
        with _cwd(folder):
            result = run_cargo_rattle("publish", "--license", "Apache-2.0", "--owner", test_publish.ME,
                                      "--url", test_publish.url_of("parser", "0.1.0"))
        self.check(result)

    def test_a_network_failure_stays_a_network_failure(self):
        self.network_error = "Name or service not known"
        status, _, err = self.run_here("search", "http", "--index", "https://index.example.org/")
        self.assertEqual(status, 1, err)
        self.assertIn("dl-unreachable", err)
        self.assertNotIn(self.SENTENCE, err)

    def test_an_index_that_exists_but_lacks_the_package_says_so_about_the_package(self):
        def fake(url, most, missing_ok=False):
            return b'{"schema": 1}' if url.endswith("config.json") else None

        cargo_rattle.fetch = fake
        (self.root / "Rattle.json").write_text(json.dumps(
            {"name": "prog", "version": "0.1.0", "crates": {}, "packages": {}}), encoding="utf-8")
        status, _, err = self.run_here("add", "tiny", "--index", "https://index.example.org/")
        self.assertEqual(status, 1, err)
        self.assertIn("add-unknown", err)
        self.assertNotIn(self.SENTENCE, err)


class OldAddresses(unittest.TestCase):
    """What was written with another index's address is the writer's own choice: it works
    while its bytes are the pinned ones, and fails with the ordinary message when they are
    not. Only the index that is configured is ever asked for a name."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        cache = self.dir / "cache"
        cache.mkdir()
        path, self.digest = make_archive(cache, "tiny", "0.1.0")
        self.bytes = path.read_bytes()
        self.entry = {"version": "0.1.0", "url": OLD_ARCHIVE, "sha256": self.digest}
        write_program(self.prog, {"tiny": self.entry})

    def vendor(self, served):
        asked = []

        def fake(url, most, missing_ok=False):
            asked.append(url)
            return served

        with mock.patch.object(cargo_rattle, "fetch", fake), _cwd(self.prog):
            got, out, err = run_cargo_rattle("vendor")
        return got, out, err, asked

    def test_an_entry_with_the_old_address_works_by_its_pinned_hash(self):
        got, out, err, asked = self.vendor(self.bytes)
        self.assertEqual(got, 0, out + err)
        self.assertEqual(asked, [OLD_ARCHIVE])  # the address that the entry names, no other
        self.assertTrue((self.prog / "vendor" / "tiny" / "Rattle.json").is_file())

    def test_a_changed_byte_is_refused_with_the_ordinary_message(self):
        changed = bytearray(self.bytes)
        changed[len(changed) // 2] ^= 1
        got, out, err, _ = self.vendor(bytes(changed))
        self.assertNotEqual(got, 0, out)
        self.assertIn("sha256", err + out)
        self.assertNotIn("another project", err + out)
        self.assertFalse((self.prog / "vendor").exists())

    def test_bytes_that_are_gone_fail_with_the_ordinary_message(self):
        def gone(url, most, missing_ok=False):
            raise cargo_rattle.Refusal("dl-status", "%s answered 404" % url)

        with mock.patch.object(cargo_rattle, "fetch", gone), _cwd(self.prog):
            got, out, err = run_cargo_rattle("vendor")
        self.assertNotEqual(got, 0, out)
        self.assertIn("404", err + out)

    def test_an_entry_of_another_index_is_never_replaced_by_the_same_name_from_ours(self):
        index = FakeIndex(self.dir / "index")
        index.add("tiny", {"0.1.0": {}, "0.2.0": {}})  # ours: other bytes, other address
        before = (self.prog / "Rattle.json").read_text(encoding="utf-8")
        (self.prog / "Rattle.lock.json").write_text(json.dumps({
            "format_version": 1, "requires": {}, "packages": [{
                "name": "tiny", "version": "0.1.0", "requires": {},
                "source": {"kind": "url", "url": OLD_ARCHIVE, "sha256": self.digest}}]}))
        for argv in (["update"], ["update", "tiny"]):
            with _cwd(self.prog), mock.patch.object(cargo_rattle, "fetch", self.no_fetch):
                got, out, err = run_cargo_rattle(*argv, "--index", str(index.folder))
            self.assertEqual(got, 0, (argv, out, err))
            self.assertEqual(json.loads((self.prog / "Rattle.json").read_text())["packages"]["tiny"],
                             self.entry, (argv, out, err))
            self.assertIn("tiny stays at 0.1.0 (its sha256 is not the index's", out)
        self.assertEqual((self.prog / "Rattle.json").read_text(encoding="utf-8"), before)

    def test_add_by_name_asks_only_the_configured_index_and_says_what_it_replaces(self):
        index = FakeIndex(self.dir / "index")
        index.add("tiny", {"0.1.0": {}})
        with _cwd(self.prog), mock.patch.object(cargo_rattle, "fetch", self.no_fetch):
            got, out, err = run_cargo_rattle("add", "tiny", "--index", str(index.folder))
        self.assertEqual(got, 0, out + err)
        self.assertIn("replaces", out + err)  # never silent
        self.assertIn(self.entry["url"], out + err)

    @staticmethod
    def no_fetch(url, most, missing_ok=False):
        raise AssertionError("asked for %s" % url)


if __name__ == "__main__":
    unittest.main()
