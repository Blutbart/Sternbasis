"""Lesen von einem Laufwerk, das wegfallen kann: Liegt ein Fehler an der Datei oder an der Verbindung?"""
import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import Drive, make_vault
from thebrain import laufwerk
from thebrain.laufwerk import AWAY, DriveGone, Reading, sentence


class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = make_vault(Path(self.tmp.name) / "T", {f"{a}/{k}.md": "x" for a in "abc" for k in range(30)})
        self.drive = Drive(self, self.root)
        self.reading = Reading(self.root)

    def read(self, rel):
        path = self.root / rel
        return self.reading.attempt(path, path.read_bytes)

    def folders(self):
        return sorted(os.path.relpath(d, self.root) for d, _, _ in self.reading.walk())

    def test_a_missing_file_is_only_a_missing_file(self):
        self.assertIsNone(self.read("a/fehlt.md"))
        self.assertIsNone(self.read("fehlt/ganz.md"))
        self.assertEqual((self.read("a/1.md"), self.reading.broken), (b"x", 0))

    def test_one_broken_file(self):
        self.drive.drop(only=lambda p: p.endswith("a/1.md"))
        self.assertIsNone(self.read("a/1.md"))
        self.assertEqual((self.read("a/2.md"), self.reading.broken), (b"x", 1))

    def test_too_many_broken_files_are_the_connection(self):
        self.drive.drop(only=lambda p: p.endswith(".md"))
        with self.assertRaises(DriveGone):
            for k in range(laufwerk.BROKEN_MAX + 1):
                self.assertIsNone(self.read(f"a/{k}.md"))
        self.assertEqual(k, laufwerk.BROKEN_MAX)

    def test_a_short_dropout_is_only_a_second_try(self):
        self.drive.drop(only=lambda p: p.endswith("a/1.md"), times=1)
        self.assertEqual((self.read("a/1.md"), self.reading.broken), (b"x", 0))

    def test_the_drive_is_gone(self):
        for error in (errno.EIO, errno.ETIMEDOUT, errno.ENOENT, errno.ENOTCONN, errno.ESTALE):
            with self.subTest(errno.errorcode[error]), self.assertRaises(DriveGone):
                self.drive.drop(error=error)
                self.read("a/1.md")
            self.drive.back()

    def test_a_lost_connection_counts_at_the_first_error(self):
        """macOS liefert Ordnerlisten auch dann noch aus dem Gedächtnis, wenn die Verbindung schon weg ist."""
        self.drive.drop(error=errno.ETIMEDOUT, only=lambda p: p.endswith(".md"))
        with self.assertRaises(DriveGone):
            self.read("a/1.md")

    def test_forbidden_files_are_checked_once_per_folder(self):
        self.drive.drop(error=errno.EACCES, only=lambda p: p.endswith(".md"))
        for k in range(30):
            self.assertIsNone(self.read(f"a/{k}.md"))
        self.assertEqual(self.reading.broken, 0)
        self.assertEqual(sum(1 for name, _ in self.drive.calls if name == "listdir"), 2)

    def test_a_forbidden_folder_is_said_as_it_is(self):
        self.drive.drop(error=errno.EPERM)
        with self.assertRaises(PermissionError):
            self.folders()

    def test_folders(self):
        self.assertEqual(self.folders(), [".", "a", "b", "c"])
        self.drive.drop(only=lambda p: p.endswith("/b"), error=errno.EACCES)
        self.assertEqual(self.folders(), [".", "a", "c"])
        self.drive.drop(only=lambda p: p.endswith("/b"))
        self.assertEqual((self.folders(), self.reading.broken), ([".", "a", "c"], 1))

    def test_a_folder_left_out_by_a_short_dropout_is_not_missing(self):
        self.drive.drop(only=lambda p: p.endswith("/b"), times=1, call="scandir")
        with self.assertRaises(DriveGone):
            self.folders()

    def test_gone_after_the_last_folder(self):
        with self.assertRaises(DriveGone):
            for folder, _, _ in self.reading.walk():
                if folder.endswith("c"):
                    self.drive.drop()

    def test_an_empty_folder_from_the_beginning(self):
        empty = make_vault(Path(self.tmp.name) / "Leer", {})
        self.assertEqual([names for _, _, names in Reading(empty).walk()], [[]])

    def test_error_without_a_path(self):
        with mock.patch.object(os, "scandir", side_effect=OSError(errno.EIO, "weg")), self.assertRaises(DriveGone):
            self.folders()


class SentenceTests(unittest.TestCase):
    def test_no_numbers_and_no_english(self):
        for e, text in ((OSError(errno.ETIMEDOUT, "Operation timed out", "/Volumes/x"), AWAY), (OSError(errno.EIO, "I/O"), AWAY),
                        (DriveGone(), AWAY), (OSError(errno.ENOSPC, "No space left on device"), "Es ist kein Platz mehr frei."),
                        (PermissionError(errno.EPERM, "Operation not permitted", "/x"), "Der Zugriff ist nicht erlaubt."),
                        (FileExistsError("„Dach“ gibt es schon."), "„Dach“ gibt es schon."), (ValueError("Ein Satz."), "Ein Satz."),
                        (KeyError("Kein Ordner."), "Kein Ordner."), (ValueError(), "")):
            with self.subTest(repr(e)):
                self.assertEqual(sentence(e), text)


if __name__ == "__main__":
    unittest.main()
