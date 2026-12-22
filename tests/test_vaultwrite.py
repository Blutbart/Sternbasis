import os
import tempfile
import unittest
from pathlib import Path

from thebrain import vaultwrite as vw


class VaultWriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "Tresor"
        self.root.mkdir()

    def test_check_rel_rejects_bad(self):
        for bad in ["", "/abs.md", "a/../b.md", "..", "a//b.md", "a\\b.md", ".git/x.md", "a/.obsidian/x",
                    "a\x00b", "x/ y.md", "./a.md", 5]:
            with self.assertRaises(ValueError, msg=repr(bad)):
                vw.check_rel(bad)
        self.assertEqual(vw.check_rel("Projekte/.claude/skills/x/SKILL.md"), "Projekte/.claude/skills/x/SKILL.md")
        self.assertEqual(vw.check_rel("Ü̈ber.md".replace("Ü̈", "Ü")), "Über.md")

    def test_check_folder_strips_trailing_slash(self):
        self.assertEqual(vw.check_folder("00 Posteingang/"), "00 Posteingang")

    def test_create_file_new_and_nested(self):
        p = vw.create_file(self.root, "A/B/neu.md", b"hallo")
        self.assertEqual(p.read_bytes(), b"hallo")
        self.assertEqual(sorted(os.listdir(self.root / "A" / "B")), ["neu.md"])  # keine Temp-Reste

    def test_new_files_are_readable_like_other_files(self):
        """Neue Dateien bekommen die üblichen Rechte des Benutzers (umask), nicht 0600 der Zwischendatei."""
        old = os.umask(0o022)
        try:
            p = vw.create_file(self.root, "neu.md", b"x")
        finally:
            os.umask(old)
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o644)

    def test_create_file_never_overwrites(self):
        (self.root / "da.md").write_text("alt", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            vw.create_file(self.root, "da.md", b"neu")
        self.assertEqual((self.root / "da.md").read_text(encoding="utf-8"), "alt")
        self.assertEqual(sorted(os.listdir(self.root)), ["da.md"])

    def test_create_rejects_symlink_dir(self):
        outside = self.base / "draussen"
        outside.mkdir()
        (self.root / "link").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            vw.create_file(self.root, "link/x.md", b"x")
        self.assertEqual(list(outside.iterdir()), [])

    def test_create_rejects_symlink_file(self):
        outside = self.base / "ziel.md"
        outside.write_text("x", encoding="utf-8")
        (self.root / "l.md").symlink_to(outside)
        with self.assertRaises((ValueError, FileExistsError)):
            vw.create_file(self.root, "l.md", b"neu")
        self.assertEqual(outside.read_text(encoding="utf-8"), "x")

    def test_replace_requires_same_fingerprint(self):
        p = vw.create_file(self.root, "Plan.md", b"eins")
        fp = vw.fingerprint(p)
        fp2 = vw.replace_file(self.root, "Plan.md", b"zwei", fp)
        self.assertEqual(p.read_bytes(), b"zwei")
        self.assertNotEqual(fp, fp2)
        with self.assertRaises(vw.WriteConflict):
            vw.replace_file(self.root, "Plan.md", b"drei", fp)  # alter Fingerabdruck
        p.write_bytes(b"von aussen")
        with self.assertRaises(vw.WriteConflict):
            vw.replace_file(self.root, "Plan.md", b"vier", fp2)
        self.assertEqual(p.read_bytes(), b"von aussen")
        with self.assertRaises(vw.WriteConflict):
            vw.replace_file(self.root, "fehlt.md", b"x", "0-0-0")

    def test_unique_name_counts_up(self):
        self.assertEqual(vw.unique_name(self.root, "Ein", "Notiz", ".md"), "Ein/Notiz.md")
        (self.root / "Ein").mkdir()
        (self.root / "Ein" / "notiz.md").write_text("x", encoding="utf-8")
        (self.root / "Ein" / "Notiz 2.md").write_text("x", encoding="utf-8")
        self.assertEqual(vw.unique_name(self.root, "Ein", "Notiz", ".md"), "Ein/Notiz 3.md")
        self.assertEqual(vw.unique_name(self.root, "", "Wurzel", ".md"), "Wurzel.md")

    def test_make_dirs(self):
        p = vw.make_dirs(self.root, "Wissen/wiki")
        self.assertTrue(p.is_dir())
        vw.make_dirs(self.root, "Wissen/wiki")  # zweimal ist kein Fehler
        (self.root / "datei").write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            vw.make_dirs(self.root, "datei")

    def test_safe_stem(self):
        self.assertEqual(vw.safe_stem("  Was: tun? [[x]] #tag / a\\b  "), "Was tun x tag a b")
        self.assertEqual(vw.safe_stem("..."), "Ohne Titel")
        self.assertLessEqual(len(vw.safe_stem("wort " * 50)), 80)


if __name__ == "__main__":
    unittest.main()


class HeaderFieldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def put(self, data: bytes, name="n.md"):
        (self.root / name).write_bytes(data)
        return vw.fingerprint(self.root / name)

    def get(self, name="n.md"):
        return (self.root / name).read_bytes()

    def test_set_field_changes_one_line(self):
        src = (b"---\n# Kommentar im Kopf\ntitel: A\nWiedervorlage: 2020-01-01\ntags:\n  - x\n---\n"
               b"Text\n- [ ] bleibt\n\nEnde ohne Zeilenumbruch")
        fp = self.put(src)
        new_fp = vw.set_header_field(self.root, "n.md", "wiedervorlage", "2030-02-03", fp)
        out = self.get()
        self.assertEqual(out, src.replace(b"Wiedervorlage: 2020-01-01", b"Wiedervorlage: 2030-02-03"))
        self.assertEqual(new_fp, vw.fingerprint(self.root / "n.md"))
        # fehlt das Feld, kommt es als letzte Zeile in den Kopf
        src = b"---\ntitel: A\n---\nText\n"
        fp = self.put(src)
        vw.set_header_field(self.root, "n.md", "wiedervorlage", "2030-02-03", fp)
        self.assertEqual(self.get(), b"---\ntitel: A\nwiedervorlage: 2030-02-03\n---\nText\n")

    def test_task_done_one_char(self):
        src = "\ufeff---\r\ntitel: A\r\n---\r\n# A\r\n- [ ] eins\r\n  * [ ]   zwei   mit  Leer\r\nEnde".encode("utf-8")
        fp = self.put(src)
        new_fp = vw.set_task_done(self.root, "n.md", 6, "zwei mit Leer", fp)
        out = self.get()
        self.assertEqual(out, src.replace(b"* [ ]   zwei", b"* [x]   zwei"))
        self.assertEqual(sum(1 for a, b in zip(src, out) if a != b), 1)  # genau ein Zeichen anders
        self.assertEqual(new_fp, vw.fingerprint(self.root / "n.md"))
        fp = vw.set_task_done(self.root, "n.md", 5, "eins", new_fp)
        self.assertIn(b"- [x] eins\r\n", self.get())

    def test_task_done_line_moved_conflict(self):
        src = b"# A\n- [ ] eins\n- [ ] zwei\n```\n- [ ] Code\n```\n"
        fp = self.put(src)
        for line, text in ((2, "zwei"), (3, "eins"), (9, "eins"), (1, "A"), (5, "Code"), (2, "ein")):
            with self.assertRaises(vw.WriteConflict, msg=(line, text)):
                vw.set_task_done(self.root, "n.md", line, text, fp)
        self.assertEqual(self.get(), src)
        # Datei inzwischen geändert (eine Zeile davor eingefügt): alter Fingerabdruck passt nicht mehr
        self.put(b"neu\n" + src)
        with self.assertRaises(vw.WriteConflict):
            vw.set_task_done(self.root, "n.md", 3, "zwei", fp)
        for bad in ((0, "eins"), ("2", "eins"), (True, "eins"), (2, "")):
            with self.assertRaises(ValueError, msg=bad):
                vw.set_task_done(self.root, "n.md", bad[0], bad[1], vw.fingerprint(self.root / "n.md"))

    def test_task_open_one_char(self):
        src = "\ufeff# A\r\n- [x] eins\r\n  * [ ] offen\r\nEnde".encode("utf-8")
        fp = self.put(src)
        new_fp = vw.set_task_open(self.root, "n.md", 2, "eins", fp)
        out = self.get()
        self.assertEqual(out, src.replace(b"- [x] eins", b"- [ ] eins"))
        self.assertEqual(sum(1 for a, b in zip(src, out) if a != b), 1)
        self.assertEqual(new_fp, vw.fingerprint(self.root / "n.md"))

    def test_task_open_upper_x(self):
        src = b"# A\n1. [X]   gro\xc3\x9f  geschrieben\n"
        fp = self.put(src)
        vw.set_task_open(self.root, "n.md", 2, "gro\u00df geschrieben", fp)
        self.assertEqual(self.get(), b"# A\n1. [ ]   gro\xc3\x9f  geschrieben\n")

    def test_task_open_conflict(self):
        src = b"# A\n- [ ] offen\n- [x] fertig\n```\n- [x] Code\n```\n"
        fp = self.put(src)
        for line, text in ((2, "offen"), (3, "offen"), (5, "Code"), (3, "fertig!"), (9, "fertig")):
            with self.assertRaises(vw.WriteConflict, msg=(line, text)):
                vw.set_task_open(self.root, "n.md", line, text, fp)
        with self.assertRaises(vw.WriteConflict):
            vw.set_task_open(self.root, "n.md", 3, "fertig", "1-2-alt")
        self.assertEqual(self.get(), src)

    def test_set_field_adds_header(self):
        fp = self.put(b"# Titel\nText")
        vw.set_header_field(self.root, "n.md", "wiedervorlage", "2030-02-03", fp)
        self.assertEqual(self.get(), b"---\nwiedervorlage: 2030-02-03\n---\n# Titel\nText")
        fp = self.put(b"")
        vw.set_header_field(self.root, "n.md", "wiedervorlage", "2030-02-03", fp)
        self.assertEqual(self.get(), b"---\nwiedervorlage: 2030-02-03\n---\n")

    def test_set_field_removes(self):
        src = b"---\ntitel: A\nwiedervorlage: 2030-02-03\nb: c\n---\nText"
        fp = self.put(src)
        vw.set_header_field(self.root, "n.md", "wiedervorlage", None, fp)
        self.assertEqual(self.get(), b"---\ntitel: A\nb: c\n---\nText")
        # nichts zu entfernen: Datei bleibt unberührt (auch die Änderungszeit)
        fp = vw.fingerprint(self.root / "n.md")
        self.assertEqual(vw.set_header_field(self.root, "n.md", "wiedervorlage", None, fp), fp)
        fp = self.put(b"ohne Kopf")
        self.assertEqual(vw.set_header_field(self.root, "n.md", "wiedervorlage", None, fp), fp)
        self.assertEqual(self.get(), b"ohne Kopf")

    def test_set_field_keeps_crlf_bom(self):
        src = b"\xef\xbb\xbf---\r\ntitel: A\r\nwiedervorlage: 2020-01-01\r\n---\r\nText\r\nmehr\r\n"
        fp = self.put(src)
        vw.set_header_field(self.root, "n.md", "wiedervorlage", "2030-02-03", fp)
        self.assertEqual(self.get(), src.replace(b"2020-01-01", b"2030-02-03"))
        src = b"\xef\xbb\xbfText\r\nmehr\r\n"
        fp = self.put(src)
        vw.set_header_field(self.root, "n.md", "wiedervorlage", "2030-02-03", fp)
        self.assertEqual(self.get(), b"\xef\xbb\xbf---\r\nwiedervorlage: 2030-02-03\r\n---\r\nText\r\nmehr\r\n")

    def test_set_field_conflict(self):
        fp = self.put(b"---\na: b\n---\n")
        (self.root / "n.md").write_bytes(b"---\na: anders\n---\n")
        with self.assertRaises(vw.WriteConflict):
            vw.set_header_field(self.root, "n.md", "wiedervorlage", "2030-02-03", fp)
        self.assertEqual(self.get(), b"---\na: anders\n---\n")
        fp = self.put(b"---\na: b\nkein Ende")
        with self.assertRaises(ValueError):
            vw.set_header_field(self.root, "n.md", "wiedervorlage", "2030-02-03", fp)
        for bad in ("2030-02-03\nx: y", "a: b"):
            fp = self.put(b"x")
            with self.assertRaises(ValueError):
                vw.set_header_field(self.root, "n.md", "wiedervorlage", bad, fp)
        with self.assertRaises(ValueError):
            vw.set_header_field(self.root, "n.md", "a b", "x", vw.fingerprint(self.root / "n.md"))


class CommentFileTests(unittest.TestCase):
    DATA = b"---\ntyp: kommentare\nnotiz: a.md\n---\n\n## x\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "Tresor"
        self.root.mkdir()
        (self.root / "a.md").write_text("# Notiz\n", encoding="utf-8")

    def test_write_comment_outside_dir_rejected(self):
        for rel in ("a.md", "Kommentare.md", "Andere/a.md", "Kommentare/../a.md", "KommentareX/a.md",
                    "Kommentare/a.txt"):
            with self.assertRaises(ValueError, msg=rel):
                vw.write_comment_file(self.root, "Kommentare", rel, self.DATA, None)
        with self.assertRaises(ValueError):  # ohne typ: kommentare
            vw.write_comment_file(self.root, "Kommentare", "Kommentare/a.md", b"# Notiz\n", None)
        with self.assertRaises(ValueError):
            vw.write_comment_file(self.root, "Kommentare", "Kommentare/a.md", b"---\ntitel: x\n---\ntyp: kommentare\n", None)
        self.assertEqual((self.root / "a.md").read_text(encoding="utf-8"), "# Notiz\n")
        self.assertFalse((self.root / "Kommentare").exists())
        # eine fremde Datei im Kommentar-Ordner wird nicht überschrieben
        (self.root / "Kommentare").mkdir()
        (self.root / "Kommentare/fremd.md").write_text("# fremd\n", encoding="utf-8")
        fp = vw.fingerprint(self.root / "Kommentare/fremd.md")
        with self.assertRaises(ValueError):
            vw.write_comment_file(self.root, "Kommentare", "Kommentare/fremd.md", self.DATA, fp)
        self.assertEqual((self.root / "Kommentare/fremd.md").read_text(encoding="utf-8"), "# fremd\n")

    def test_write_comment_conflict(self):
        fp = vw.write_comment_file(self.root, "Kommentare", "Kommentare/sub/a.md", self.DATA, None)
        with self.assertRaises(vw.WriteConflict):
            vw.write_comment_file(self.root, "Kommentare", "Kommentare/sub/a.md", self.DATA, None)
        with self.assertRaises(vw.WriteConflict):
            vw.write_comment_file(self.root, "Kommentare", "Kommentare/sub/a.md", self.DATA + b"neu", "1-2-alt")
        fp2 = vw.write_comment_file(self.root, "Kommentare", "Kommentare/sub/a.md", self.DATA + b"neu\n", fp)
        self.assertNotEqual(fp, fp2)
        self.assertTrue((self.root / "Kommentare/sub/a.md").read_bytes().endswith(b"neu\n"))


class MoveToTrashBasics(unittest.TestCase):
    def test_move_to_trash_uses_helper_only(self):
        import tempfile
        from pathlib import Path
        from thebrain import vaultwrite as vw
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "a.md").write_text("x", encoding="utf-8")
            seen = []

            def helper(p):
                seen.append(p)
                Path(p).rename(root.parent / (Path(t).name + "-weg.md"))
                return True, ""
            with self.assertRaises(ValueError):
                vw.move_to_trash(root, "a.md", vw.fingerprint(root / "a.md"), None)
            self.assertTrue((root / "a.md").exists())
            vw.move_to_trash(root, "a.md", vw.fingerprint(root / "a.md"), helper)
            self.assertEqual(seen, [str(root / "a.md")])
            self.assertFalse((root / "a.md").exists())
            (root.parent / (Path(t).name + "-weg.md")).rename(root / "b.md")
