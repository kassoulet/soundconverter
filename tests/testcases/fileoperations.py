#!/usr/bin/python3
#
# SoundConverter - GNOME application for converting between audio formats.
# Copyright 2004 Lars Wirzenius
# Copyright 2005-2025 Gautier Portet
# Copyright 2020-2025 Sezanzeb
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; version 3 of the License.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA 02111-1307
# USA

import logging
import os
import tempfile
import unittest

from soundconverter.util.fileoperations import (
    beautify_uri,
    filename_to_uri,
    is_uri,
    split_uri,
    vfs_walk,
)
from soundconverter.util.logger import Formatter


class Fileoperations(unittest.TestCase):
    def test_split_uri(self):
        scheme, path = split_uri("file:///one/two/three")
        self.assertEqual(scheme, "file://")
        self.assertEqual(path, "/one/two/three")

        scheme, path = split_uri("file:///three")
        self.assertEqual(scheme, "file://")
        self.assertEqual(path, "/three")

        scheme, path = split_uri("ftp://foo@bar:1234:/one/two/three")
        self.assertEqual(scheme, "ftp://foo@bar:1234:")
        self.assertEqual(path, "/one/two/three")

        scheme, path = split_uri("file://hostname/")
        self.assertEqual(scheme, "file://hostname")
        self.assertEqual(path, "/")

    def test_wrong_type(self):
        error = None
        try:
            split_uri([1, 2, 3])
        except Exception as e:
            error = e
        self.assertIsNotNone(error)

    def test_is_uri(self):
        self.assertTrue(is_uri("file:///one/two/three"))
        self.assertTrue(is_uri("file://hostname/three"))
        self.assertTrue(is_uri("ftp://foo@bar:1234:/one/two/three"))

        self.assertFalse(is_uri("/folder/file"))
        self.assertFalse(is_uri("./folder/file"))
        self.assertFalse(is_uri("folder/file"))

        self.assertFalse(is_uri("file///one/two/three"))
        self.assertFalse(is_uri("file:/three"))
        self.assertFalse(is_uri("://foo@bar:1234:/one/two/three"))
        self.assertFalse(is_uri("file://"))


class WalkTest(unittest.TestCase):
    def test_symlinks(self):
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(f"{folder}/a/sub")
            for path in ["a/1.wav", "a/sub/ä 2.wav"]:
                with open(f"{folder}/{path}", "w"):
                    pass
            os.symlink("1.wav", f"{folder}/a/link.wav")
            os.symlink("missing", f"{folder}/a/broken.wav")
            os.symlink("a", f"{folder}/b")
            # those would never end
            os.symlink(".", f"{folder}/a/loop")
            os.symlink("..", f"{folder}/a/sub/loop")

            expected = [
                f"{folder}/{path}"
                for parent in ["a", "b"]
                for path in [
                    f"{parent}/1.wav",
                    f"{parent}/link.wav",
                    f"{parent}/sub/ä 2.wav",
                ]
            ]
            files = vfs_walk(filename_to_uri(folder))
            self.assertCountEqual([beautify_uri(uri) for uri in files], expected)


class LoggerTest(unittest.TestCase):
    def test_control_characters(self):
        record = logging.LogRecord(
            "", logging.INFO, "", 0, "title: %s\n", ("\x1b[31m\x9bäズ",), None
        )
        self.assertEqual(Formatter().format(record), "title: \ufffd[31m\ufffdäズ\n")


if __name__ == "__main__":
    unittest.main()
