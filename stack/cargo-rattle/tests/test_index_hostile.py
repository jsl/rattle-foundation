# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""What an index (somebody else's) can and cannot do to a person who adds a package by name: change
the bytes of a version that is locked, offer a yanked version, put control characters into a text,
send the download somewhere else, or answer with far too much. Each case here is a thing that a
hostile or broken index does; the tool's answer is the assertion. No test opens a connection:
`fetch` is replaced, or the https handler of urllib is (for the redirect and size cases that
are `fetch`'s own).

Run: python3 -m unittest discover -s tests -v
"""

import email.message
import io
import json
import tempfile
import unittest
import urllib.request
import urllib.response
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_update import FakeIndex, entry, sha_of, url_of

OTHER = "ab" * 32


class Program(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.index = FakeIndex(self.dir / "index")
        self.manifest = self.prog / "Rattle.json"
        self.lock = self.prog / "Rattle.lock.json"

    def run_cr(self, *argv, code=0):
        with _cwd(self.prog), mock.patch.object(cargo_rattle, "fetch", self.no_fetch):
            got, out, err = run_cargo_rattle(*argv)
        self.assertEqual(got, code, out + err)
        return out, err

    @staticmethod
    def no_fetch(url, most, missing_ok=False):
        raise AssertionError("asked for %s" % url)

    def package_file(self, name):
        return self.index.folder / "packages" / name[:2] / (name + ".json")

    def packages(self):
        return json.loads(self.manifest.read_text())["packages"]


class AVersionThatChanged(Program):
    """The index gives other bytes (another sha256) for a version that is in Rattle.json and
    in the lock. A version of an index never changes, so this is an attack or a mistake."""

    def setUp(self):
        super().setUp()
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": {}})
        self.manifest.write_text(json.dumps({"packages": {"tiny": entry("tiny", "0.1.0")}}))
        self.lock.write_text(json.dumps({
            "format_version": 1, "requires": {}, "packages": [{
                "name": "tiny", "version": "0.1.0", "requires": {},
                "source": {"kind": "url", "url": url_of("tiny", "0.1.0"),
                           "sha256": sha_of("tiny", "0.1.0")}}]}))
        path = self.package_file("tiny")
        path.write_text(path.read_text().replace(sha_of("tiny", "0.1.0"), OTHER),
                        encoding="utf-8", newline="\n")  # 0.1.0 has other bytes now

    def test_update_never_moves_a_version_to_other_bytes(self):
        before = self.manifest.read_text()
        out, _ = self.run_cr("update", "tiny", "--index", str(self.index.folder))
        self.assertIn("tiny stays at 0.1.0 (its sha256 is not the index's for this version)", out)
        self.assertEqual(self.manifest.read_text(), before)

    def test_add_of_that_version_says_that_the_bytes_are_not_the_ones_it_had(self):
        out, err = self.run_cr("add", "tiny@0.1.0", "--index", str(self.index.folder))
        self.assertIn("it replaces tiny 0.1.0", out)  # never silent
        self.assertIn("warning: this index gives tiny 0.1.0 another sha256", err)
        self.assertIn(sha_of("tiny", "0.1.0"), err)  # the one that was there
        self.assertIn(OTHER, err)  # and the new one

    def test_after_that_add_the_lock_refuses_until_it_is_made_again_on_purpose(self):
        self.run_cr("add", "tiny@0.1.0", "--index", str(self.index.folder))
        self.assertEqual(self.packages()["tiny"]["sha256"], OTHER)
        _, err = self.run_cr("lock", "--locked", code=1)
        self.assertIn("tiny", err)
        self.assertIn("source", err)  # the lock's source is not the entry's
        self.assertEqual(json.loads(self.lock.read_text())["packages"][0]["source"]["sha256"],
                         sha_of("tiny", "0.1.0"))  # the lock was not touched

    def test_the_same_bytes_again_say_nothing_of_the_kind(self):
        FakeIndex(self.dir / "other").add("tiny", {"0.1.0": {}})
        _, err = self.run_cr("add", "tiny@0.1.0", "--index", str(self.dir / "other"))
        self.assertEqual(err, "")


class AYankedVersion(Program):
    def test_a_yanked_newest_version_is_passed_over_and_a_named_one_is_warned_about(self):
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": {}}, yanked=["0.1.1"])
        out, _ = self.run_cr("add", "tiny", "--index", str(self.index.folder))
        self.assertIn("added tiny 0.1.0", out)
        out, _ = self.run_cr("add", "tiny@0.1.1", "--index", str(self.index.folder))
        self.assertIn("is yanked", out)

    def test_a_yank_after_the_lock_changes_nothing_that_is_locked(self):
        self.index.add("tiny", {"0.1.0": {}}, yanked=["0.1.0"])
        self.manifest.write_text(json.dumps({"packages": {"tiny": entry("tiny", "0.1.0")}}))
        before = self.manifest.read_text()
        out, _ = self.run_cr("update", "--index", str(self.index.folder))
        self.assertEqual(self.manifest.read_text(), before)


class TextsOfTheIndex(Program):
    def record_with(self, **fields):
        """tiny 0.1.0 with `fields` instead of the good ones."""
        record = {"t": "version", "vers": "0.1.0", "url": url_of("tiny", "0.1.0"),
                  "sha256": sha_of("tiny", "0.1.0"), "size": 100, "crates": ["tiny"],
                  "requires": {}, "license": "MIT"}
        record.update(fields)
        path = self.package_file("tiny")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"t":"owners","github":[{"id":1,"login":"x"}]}\n'
                        + json.dumps(record, separators=(",", ":")) + "\n",
                        encoding="utf-8", newline="\n")

    def test_a_url_with_a_control_character_or_another_form_is_not_written(self):
        for url in ("https://example.org/a\x1b[2Jb.zip", "http://example.org/t.zip",
                    "https://user@example.org/t.zip", "https://example.org:8443/t.zip",
                    "https://example.org/../t.zip", "https://example.org/t.zip?x=1",
                    "file:///etc/passwd", "https://exam\u202eple.org/t.zip", ""):
            with self.subTest(url=url):
                self.record_with(url=url)
                _, err = self.run_cr("add", "tiny", "--index", str(self.index.folder), code=1)
                self.assertIn("index-invalid", err)
                self.assertNotIn("\x1b", err)
                self.assertNotIn("\u202e", err)
                self.assertFalse(self.manifest.exists())

    def test_a_sha256_of_the_wrong_form_is_not_written(self):
        for digest in ("AB" * 32, "ab" * 31, "zz" * 32, 12, None):
            with self.subTest(digest=digest):
                self.record_with(sha256=digest)
                _, err = self.run_cr("add", "tiny", "--index", str(self.index.folder), code=1)
                self.assertFalse(self.manifest.exists())

    def test_what_a_version_requires_has_the_form_of_names_and_versions_or_is_refused(self):
        for requires in ({"ok": "0.1.0\x1b[2J"}, {"ok\x1b[2J": "0.1.0"}, {"ok": "^0.1"},
                         {"Ok": "0.1.0"}, {"ok": 1}):
            with self.subTest(requires=requires):
                self.record_with(requires=requires)
                out, err = self.run_cr("add", "tiny", "--index", str(self.index.folder), code=1)
                self.assertIn("index-invalid", err)
                self.assertNotIn("\x1b", out + err)
                self.assertFalse(self.manifest.exists())

    def test_a_version_text_with_a_control_character_is_not_a_version(self):
        self.record_with(vers="0.1.0\x1b[2J")
        _, err = self.run_cr("add", "tiny", "--index", str(self.index.folder), code=1)
        self.assertNotIn("\x1b", err)
        self.assertFalse(self.manifest.exists())

    def test_a_description_is_cleaned_in_a_folder_and_in_search_json(self):
        self.record_with(description="x\x1b]0;owned\x07 \u202egnp.exe")
        out, _ = self.run_cr("search", "--index", str(self.index.folder))
        for bad in ("\x1b", "\x07", "\u202e"):
            self.assertNotIn(bad, out)
        listing = json.dumps([{"name": "tiny", "version": "0.1.0", "yanked": False,
                               "description": "x\x1b]0;owned\x07 \u202egnp.exe"}]).encode()
        with mock.patch.object(cargo_rattle, "fetch", lambda *a, **k: listing), \
                _cwd(self.prog):
            got, out, err = run_cargo_rattle("search", "--index", "https://index.example.org/")
        self.assertEqual(got, 0, err)
        for bad in ("\x1b", "\x07", "\u202e"):
            self.assertNotIn(bad, out)


class Opener:
    """What `fetch` sees on the wire, made by urllib's own handlers: `answers` maps an address
    to (code, headers, body) and `served` counts the bytes that were read from a body."""

    def __init__(self, answers):
        self.answers, self.asked, self.served = answers, [], 0

    def __call__(self, request):
        url = request.full_url
        self.asked.append(url)
        code, headers, body = self.answers[url]
        message = email.message.Message()
        for key, value in headers.items():
            message[key] = value
        opener = self

        class Body(io.RawIOBase):
            def __init__(self):
                self.left = body if isinstance(body, int) else len(body)
                self.at = 0

            def readable(self):
                return True

            def readinto(self, buffer):
                n = min(len(buffer), self.left)
                chunk = (b"x" * n) if isinstance(body, int) else body[self.at:self.at + n]
                buffer[:n] = chunk
                self.left -= n
                self.at += n
                opener.served += n
                return n

        reply = urllib.response.addinfourl(io.BufferedReader(Body()), message, url, code)
        reply.msg = "answer"
        return reply


class WhatFetchDoes(unittest.TestCase):
    def fetch(self, answers, url, most, **kw):
        opener = Opener(answers)
        with mock.patch.object(urllib.request.HTTPSHandler, "https_open",
                               lambda handler, request: opener(request)):
            try:
                return cargo_rattle.fetch(url, most, **kw), opener
            except cargo_rattle.Refusal as refusal:
                return refusal, opener

    def test_a_redirect_to_http_is_refused_and_the_other_address_is_never_asked(self):
        got, opener = self.fetch({"https://i.example.org/a": (302, {"Location": "http://evil.example/a"}, b"")},
                                 "https://i.example.org/a", 100)
        self.assertEqual(got.code, "dl-scheme")
        self.assertEqual(opener.asked, ["https://i.example.org/a"])

    def test_a_redirect_to_another_https_host_is_followed_and_what_it_gives_is_still_checked(self):
        """The index may serve from a CDN: that is not an attack by itself. What a download is
        protected by is the sha256 of the entry, which `vendor` and the build check against the bytes
        (test_own_index.py: a changed byte is refused); and the size limit applies after it."""
        answers = {"https://i.example.org/a": (302, {"Location": "https://cdn.example.net/a"}, b""),
                   "https://cdn.example.net/a": (200, {}, b"hello")}
        got, opener = self.fetch(answers, "https://i.example.org/a", 100)
        self.assertEqual(got, b"hello")
        self.assertEqual(opener.asked, ["https://i.example.org/a", "https://cdn.example.net/a"])
        answers["https://cdn.example.net/a"] = (200, {}, b"x" * 101)
        got, _ = self.fetch(answers, "https://i.example.org/a", 100)
        self.assertEqual(got.code, "dl-too-big")

    def test_a_chain_of_more_than_three_redirects_stops(self):
        answers = {"https://i.example.org/%d" % i: (302, {"Location": "https://i.example.org/%d" % (i + 1)}, b"")
                   for i in range(6)}
        got, opener = self.fetch(answers, "https://i.example.org/0", 100)
        self.assertIsInstance(got, cargo_rattle.Refusal)
        self.assertLessEqual(len(opener.asked), 5)  # the first and three more, not a loop to the end

    def test_a_loop_of_redirects_stops(self):
        answers = {"https://i.example.org/a": (302, {"Location": "https://i.example.org/a"}, b"")}
        got, opener = self.fetch(answers, "https://i.example.org/a", 100)
        self.assertIsInstance(got, cargo_rattle.Refusal)
        self.assertLessEqual(len(opener.asked), 5)

    def test_a_package_file_over_the_limit_is_refused_and_not_read_to_the_end(self):
        url = "https://i.example.org/packages/ti/tiny.json"
        huge = 1 << 30  # a gigabyte that is never sent
        got, opener = self.fetch({url: (200, {"Content-Length": str(huge)}, huge)}, url,
                                 cargo_rattle.MOST_FILE + 1)
        self.assertEqual(got.code, "dl-too-big")
        self.assertLess(opener.served, 4 * cargo_rattle.MOST_FILE)  # it stopped reading

    def test_a_package_file_of_exactly_one_byte_over_is_refused_by_the_reader(self):
        data = b"x" * (cargo_rattle.MOST_FILE + 1)

        class One:
            local, where, known = False, "https://i.example.org/", True

            def read(self, rel):
                return data

        with self.assertRaises(cargo_rattle.Refusal) as caught:
            cargo_rattle.read_package(One(), "tiny")
        self.assertEqual(caught.exception.code, "file-size")

    def test_search_json_over_the_limit_is_refused_before_it_is_parsed(self):
        url = "https://i.example.org/search.json"
        huge = 1 << 30
        got, opener = self.fetch({url: (200, {}, huge)}, url, cargo_rattle.MOST_SEARCH)
        self.assertEqual(got.code, "dl-too-big")
        self.assertLess(opener.served, 4 * cargo_rattle.MOST_SEARCH)

    def test_the_request_asks_for_no_content_coding_and_says_who_it_is(self):
        seen = []

        def https_open(handler, request):
            seen.append(dict(request.header_items()))
            return Opener({request.full_url: (200, {}, b"ok")})(request)

        with mock.patch.object(urllib.request.HTTPSHandler, "https_open", https_open):
            cargo_rattle.fetch("https://i.example.org/a", 10)
        headers = {k.lower(): v for k, v in seen[0].items()}
        self.assertEqual(headers["accept-encoding"], "identity")
        self.assertTrue(headers["user-agent"].startswith("cargo-rattle/"))
        self.assertNotIn("authorization", headers)
        self.assertNotIn("cookie", headers)


if __name__ == "__main__":
    unittest.main()
