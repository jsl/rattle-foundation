# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""The name of the Linux package on the release page is written in messages and pages of this folder. A name
that is wrong sends a newcomer to a download that is a 404, so every one of them has to be the name that
`cargo-rattle` itself holds, and a message for a user without a compiler names the one-line install first.

Run: python3 -m unittest discover -s tests -v
"""

import re
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base
from test_cargo_rattle import cargo_rattle

FOLDER = Path(__file__).resolve().parent.parent
PLACES = [FOLDER / "cargo-rattle", FOLDER / "README.md", FOLDER / "PROVE-PACKAGE.md",
          FOLDER.parent.parent / "rattle" / "bootstrap" / "release" / "README-linux.md"]
NAME = re.compile(r"rattle-x86_64-(linux|windows)\.(tar\.[a-z0-9]+|zip)")


class PackageNames(unittest.TestCase):
    def test_every_name_of_a_package_is_the_one_on_the_release_page(self):
        held = {"linux": cargo_rattle.LINUX_PACKAGE, "windows": cargo_rattle.WINDOWS_PACKAGE}
        seen = 0
        for place in PLACES:
            if not place.is_file():
                continue  # the compiler package's own readme is not in a copy of this folder alone
            for number, line in enumerate(place.read_text(encoding="utf-8").splitlines(), 1):
                for found in NAME.finditer(line):
                    seen += 1
                    self.assertEqual(found.group(0), held[found.group(1)], "%s:%d" % (place.name, number))
        self.assertGreater(seen, 4)

    def test_the_unpack_lines_use_tar_xf_for_an_xz_archive(self):
        for place in PLACES[2:]:
            if place.is_file():
                text = place.read_text(encoding="utf-8")
                self.assertNotIn("tar xzf rattle-x86_64-linux", text, place.name)


class NoCompiler(Base):
    def test_the_message_names_the_install_line_before_a_download(self):
        for windows, package in ((False, cargo_rattle.LINUX_PACKAGE), (True, cargo_rattle.WINDOWS_PACKAGE)):
            with self.subTest(windows=windows):
                folder = self.project("p%d" % windows)
                with mock.patch.object(cargo_rattle, "IS_WINDOWS", windows):
                    code, _, err = self.run_in(folder, "build")
                self.assertEqual(code, 1)
                self.assertIn("no Rattle compiler found", err)
                self.assertIn(cargo_rattle.INSTALL_PAGE, err)
                self.assertIn(package, err)
                self.assertLess(err.index(cargo_rattle.INSTALL_PAGE), err.index(package))


if __name__ == "__main__":
    unittest.main()
