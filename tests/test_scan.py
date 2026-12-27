import os
import tempfile
import unicodedata
import unittest
from pathlib import Path

from tests.helpers import make_vault
from thebrain.scan import scan_vault


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "v"

    def test_finds_md_sorted_and_nfc(self):
        nfd = unicodedata.normalize("NFD", "Über.md")
        make_vault(self.root, {"b.md": "x", nfd: "x", "a/c.MD": "x", "a/n.txt": "x"})
        res = scan_vault(self.root, [])
        self.assertEqual(res.notes, sorted(["Über.md", "a/c.MD", "b.md"]))
        self.assertIn("Über.md", res.notes)
        self.assertTrue(all(unicodedata.is_normalized("NFC", n) for n in res.notes))
        # Die echte Schreibweise auf der Platte bleibt auffindbar (zum Lesen)
        self.assertTrue((self.root / res.disk_paths.get("Über.md", "Über.md")).is_file())

    def test_excludes_dirname_anywhere(self):
        make_vault(self.root, {"a/.git/x.md": "x", ".git/y.md": "x", "a/ok.md": "x"})
        self.assertEqual(scan_vault(self.root, [".git/"]).notes, ["a/ok.md"])

    def test_excludes_root_path(self):
        make_vault(self.root, {"Archiv/x.md": "x", "b/Archiv/y.md": "x"})
        self.assertEqual(scan_vault(self.root, ["/Archiv/"]).notes, ["b/Archiv/y.md"])
        self.assertEqual(scan_vault(self.root, ["b/Archiv/"]).notes, scan_vault(self.root, ["/b/Archiv/"]).notes)
        self.assertEqual(scan_vault(self.root, ["/b/Archiv/y.md"]).notes, scan_vault(self.root, ["/b/"]).notes)

    def test_capitals_do_not_matter(self):
        """Der Mac unterscheidet „Privat“ und „privat“ nicht. Auf der NAS käme der Ordner sonst unbemerkt doch ans Licht."""
        make_vault(self.root, {"b/Privat/x.md": "x", "b/ÄRZTE/y.md": "x", "b/Tagebuch.md": "x", "b/ok.md": "x"})
        self.assertEqual(scan_vault(self.root, ["privat/", "ärzte", "/B/TAGE*.md"]).notes, ["b/ok.md"])

    def test_file_pattern(self):
        make_vault(self.root, {"a.tmp.md": "x", "b.md": "x"})
        self.assertEqual(scan_vault(self.root, ["*.tmp.md"]).notes, ["b.md"])

    def test_icloud_placeholder_skipped(self):
        make_vault(self.root, {".Notiz.md.icloud": "x", "ok.md": "x"})
        res = scan_vault(self.root, [])
        self.assertEqual(res.notes, ["ok.md"])
        self.assertEqual(res.skipped, [(".Notiz.md.icloud", "icloud-platzhalter")])

    def test_symlink_not_followed(self):
        make_vault(self.root, {"a.md": "x"})
        try:
            os.symlink(self.root, self.root / "schleife")
            os.symlink(self.root / "a.md", self.root / "link.md")
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks nicht möglich")
        res = scan_vault(self.root, [])
        self.assertEqual(res.notes, ["a.md"])
        self.assertIn(("link.md", "symlink"), res.skipped)

    def test_extra_exclude_file(self):
        make_vault(self.root, {"INDEX.md": "x", "b.md": "x"})
        res = scan_vault(self.root, [], extra_exclude_files=["INDEX.md"])
        self.assertEqual(res.notes, ["b.md"])
        self.assertEqual(res.skipped, [])

    def test_originals_are_every_file_below_raw(self):
        root = make_vault(Path(self.tmp.name) / "roh", {
            "A/raw/brief.md": "x", "A/raw/2029/plan.docx": b"x", "A/raw/bild.png": b"x", "A/raw/.DS_Store": b"x",
            "A/raw/Neu ohne Endung": b"x", "A/wiki/x.md": "x", "A/tabelle.xlsx": b"x", "raw/ganz oben.eml": b"x"})
        r = scan_vault(root, ["/A/raw/geheim/"])
        self.assertEqual(r.originals, ["A/raw/2029/plan.docx", "A/raw/Neu ohne Endung", "A/raw/bild.png", "A/raw/brief.md",
                                       "raw/ganz oben.eml"])
        self.assertEqual(r.assets, ["A/raw/bild.png"])  # nur, was die App auch anzeigen kann

    def test_only_a_part_of_the_folder(self):
        """Dieselben Regeln und Pfade wie beim ganzen Ordner."""
        make_vault(self.root, {"B/wiki/a.md": "x", "B/wiki/Entwurf/b.md": "x", "B/raw/c.md": "x", "d.md": "x"})
        self.assertEqual(scan_vault(self.root, ["Entwurf/"], top="B/wiki").notes, ["B/wiki/a.md"])
        self.assertEqual(scan_vault(self.root, ["/B/"], top="B/wiki").notes, [], "liegt in einem ausgeschlossenen Ordner")
        self.assertEqual(scan_vault(self.root, ["wiki/"], top="B/wiki").notes, [])
        self.assertEqual(scan_vault(self.root, [], top="gibt/es/nicht").notes, [])

    def test_missing_root_raises(self):
        with self.assertRaises(FileNotFoundError):
            scan_vault(self.root, [])


if __name__ == "__main__":
    unittest.main()


class AssetScanTests(unittest.TestCase):
    def test_scan_collects_assets_with_exclude(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "v"
            nfd_dir = unicodedata.normalize("NFD", "Bilder Ä")
            make_vault(root, {f"{nfd_dir}/Bild 1.png": b"x", ".git/a.png": b"x", "doc.PDF": b"x",
                              "n.md": "x", "x.txt": "x", "Archiv/z.jpg": b"x", "c.tmp.png": b"x"})
            res = scan_vault(root, [".git/", "/Archiv/", "c.tmp.*"])
            self.assertEqual(res.assets, ["Bilder Ä/Bild 1.png", "doc.PDF"])
            self.assertEqual(res.notes, ["n.md"])
            self.assertTrue((root / res.disk_paths.get("Bilder Ä/Bild 1.png", "Bilder Ä/Bild 1.png")).is_file())
