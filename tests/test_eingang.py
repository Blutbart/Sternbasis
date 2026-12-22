"""Neues hineingeben: unverändert nach raw/, nie doppelt, nie überschreiben."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from tests.helpers import make_vault
from tests.test_buero import docx, para
from thebrain import eingang

DAY = date(2030, 1, 6)


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = make_vault(Path(self.tmp.name) / "T", {"Haus/raw/alt.pdf": b"%PDF alt", "Haus/wiki/start.md": "# Start\n"})

    def put(self, name, data=b"neu", rel="Haus"):
        return eingang.put_file(self.root, rel, name, data)

    def test_file_lands_unchanged_in_raw(self):
        got = self.put("Vertrag 2029.docx", b"\x00\x01egal")
        self.assertEqual(got, {"path": "Haus/raw/Vertrag 2029.docx", "known": False})
        self.assertEqual((self.root / got["path"]).read_bytes(), b"\x00\x01egal")

    def test_same_name_gets_a_number(self):
        self.assertEqual(self.put("alt.pdf")["path"], "Haus/raw/alt 2.pdf")
        self.assertEqual((self.root / "Haus/raw/alt.pdf").read_bytes(), b"%PDF alt")

    def test_same_content_is_not_stored_twice(self):
        make_vault(self.root, {"Haus/raw/2029/brief.txt": "Hallo"})
        self.assertEqual(self.put("anderer name.txt", b"Hallo"), {"path": "Haus/raw/2029/brief.txt", "known": True})
        self.assertFalse((self.root / "Haus/raw/anderer name.txt").exists())

    def test_names_are_made_safe(self):
        for name, want in (("../../etc/passwd", "passwd"), (".geheim.txt", "geheim.txt"), ("a/b\\c:d?.PDF", "c d.pdf"),
                           ("Ohne Endung", "Ohne Endung"), ("x.sehrlangeendung", "x.sehrlangeendung"), ("???.md", "Datei.md")):
            self.assertEqual(Path(self.put(name, name.encode())["path"]).name, want, name)

    def test_empty_and_huge_files_are_refused(self):
        for data in (b"", None):
            with self.assertRaises(ValueError):
                self.put("a.txt", data)
        with self.assertRaises(ValueError) as cm:
            eingang.put_file(self.root, "Haus", "a.bin", bytes(9), limit=8)
        self.assertIn("groß", str(cm.exception))

    def test_raw_is_made_when_missing_but_not_the_brain(self):
        self.assertEqual(eingang.put_file(self.root, "", "a.txt", b"x")["path"], "raw/a.txt")
        with self.assertRaises(FileNotFoundError):
            self.put("a.txt", rel="Gibt es nicht")

    def test_note(self):
        got = eingang.put_note(self.root, "Haus", "", "Dachdecker kommt am 3.2.\nKostet 1.200 Euro.\n", DAY)
        self.assertEqual(got["path"], "Haus/raw/2030-01-06 Dachdecker kommt am 3.2.md")
        self.assertEqual((self.root / got["path"]).read_text(encoding="utf-8"),
                         "Dachdecker kommt am 3.2.\nKostet 1.200 Euro.\n")
        got = eingang.put_note(self.root, "Haus", "Idee: Garten?", "Beete drehen", DAY)
        self.assertEqual(got["path"], "Haus/raw/2030-01-06 Idee Garten.md")
        self.assertEqual((self.root / got["path"]).read_text(encoding="utf-8"), "# Idee: Garten?\n\nBeete drehen\n")
        with self.assertRaises(ValueError):
            eingang.put_note(self.root, "Haus", "Titel", "  \n", DAY)

    def test_describe_for_the_prompt(self):
        make_vault(self.root, {"Haus/raw/foto.jpg": b"\xff\xd8x", "Haus/raw/plan.dwg": b"AC\x00\x01", "Haus/raw/b.docx": b"kaputt"})
        got = eingang.describe(self.root, "Haus", ["Haus/raw/alt.pdf", "Haus/raw/foto.jpg", "Haus/raw/plan.dwg",
                                                   "Haus/raw/b.docx", "Haus/raw/weg.md", "Haus/wiki/start.md"])
        self.assertIn("- `raw/alt.pdf`\n- `raw/foto.jpg`\n", got)
        self.assertIn("`raw/plan.dwg` (dieses Format kannst du nicht lesen)", got)
        self.assertIn("`raw/b.docx` (dieses Format kannst du nicht lesen)", got)
        make_vault(self.root, {"Haus/raw/gut.docx": docx(para("Miete 800 Euro"))})
        got = eingang.describe(self.root, "Haus", ["Haus/raw/gut.docx"])
        self.assertTrue(got.startswith("- `raw/gut.docx` (Text steht unten)\n"), got)
        self.assertIn("### Text aus `raw/gut.docx`\n\nMiete 800 Euro\n", got)
        got = eingang.describe(self.root, "Haus", ["Haus/raw/weg.md", "Haus/raw/alt.pdf", "Haus/wiki/start.md"])
        self.assertNotIn("weg.md", got)
        self.assertNotIn("start.md", got)


if __name__ == "__main__":
    unittest.main()
