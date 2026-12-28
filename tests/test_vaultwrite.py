import errno
import os
import tempfile
import threading
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import Drive, make_vault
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
        self.assertEqual(vw.check_folder("Mein Eingang/"), "Mein Eingang")

    def test_create_file_new_and_nested(self):
        p = vw.create_file(self.root, "A/B/neu.md", b"hallo")
        self.assertEqual(p.read_bytes(), b"hallo")
        self.assertEqual(sorted(os.listdir(self.root / "A" / "B")), ["neu.md"])  # keine Temp-Reste

    def test_names_with_umlauts_in_two_parts(self):
        """So kommen sie manchmal vom Mac auf die NAS. Dort wäre „ü“ als ein Zeichen ein zweiter Name."""
        old = unicodedata.normalize("NFD", "Küche")
        (self.root / old).mkdir()
        (self.root / old / f"{old}.md").write_bytes(b"alt")
        page = f"{unicodedata.normalize('NFC', old)}/{unicodedata.normalize('NFC', old)}.md"
        vw.replace_file(self.root, page, b"neu", vw.fingerprint(vw.target(self.root, page)))
        with self.assertRaises(FileExistsError):
            vw.create_file(self.root, page, b"x")
        vw.create_file(self.root, page.replace(".md", " 2.md"), b"x")
        self.assertEqual((len(os.listdir(self.root)), len(os.listdir(self.root / old))), (1, 2))
        self.assertEqual((self.root / old / f"{old}.md").read_bytes(), b"neu")

    def test_new_files_are_readable_like_other_files(self):
        """Neue Dateien bekommen die üblichen Rechte des Benutzers (umask), nicht 0600 der Zwischendatei."""
        old = os.umask(0o022)
        try:
            p = vw.create_file(self.root, "neu.md", b"x")
        finally:
            os.umask(old)
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o644)

    def test_a_lost_answer_does_not_hide_the_new_file(self):
        """Ein Netzlaufwerk legt die Datei an, aber seine Antwort geht verloren. Dann ist sie trotzdem angelegt."""
        link = os.link
        for number in (errno.EEXIST, errno.EIO, errno.ETIMEDOUT, errno.ENOTSUP):
            def lost(a, b):
                link(a, b)
                raise OSError(number, os.strerror(number))
            with self.subTest(errno.errorcode[number]), mock.patch.object(os, "link", side_effect=lost):
                self.assertEqual(vw.create_file(self.root, f"neu{number}.md", b"neu").read_bytes(), b"neu")
        self.assertEqual(len(os.listdir(self.root)), 4, "die Zwischendateien sind weg")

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


class MoveFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "T"
        make_vault(self.root, {"B/wiki/haus/alt.md": "# Alt\n", "B/wiki/haus/neu.md": "# Neu\n", "B/raw/a.md": "x"})

    def fp(self, rel):
        return vw.fingerprint(self.root / rel)

    def move(self, a, b, fp=None):
        return vw.move_file(self.root, a, b, fp or self.fp(a), "B/wiki")

    def test_moves_into_a_new_folder_and_keeps_the_time(self):
        os.utime(self.root / "B/wiki/haus/alt.md", ns=(5_000_000_000, 5_000_000_000))
        p = self.move("B/wiki/haus/alt.md", "B/wiki/archiv/alt.md")
        self.assertEqual((p.read_text(encoding="utf-8"), p.stat().st_mtime_ns), ("# Alt\n", 5_000_000_000))
        self.assertFalse((self.root / "B/wiki/haus/alt.md").exists())

    def test_never_overwrites(self):
        with self.assertRaises(FileExistsError):
            self.move("B/wiki/haus/alt.md", "B/wiki/haus/neu.md")
        self.assertEqual((self.root / "B/wiki/haus/neu.md").read_text(encoding="utf-8"), "# Neu\n")
        self.assertTrue((self.root / "B/wiki/haus/alt.md").exists())

    def test_only_pages_inside_the_given_folder(self):
        for a, b in (("B/raw/a.md", "B/wiki/a.md"), ("B/wiki/haus/alt.md", "B/raw/alt.md"),
                     ("B/wiki/haus/alt.md", "B/wiki/alt.txt"), ("B/wiki/haus/alt.md", "B/wiki/../alt.md")):
            with self.assertRaises(ValueError, msg=(a, b)):
                self.move(a, b)

    def test_changed_or_missing_page(self):
        with self.assertRaises(vw.WriteConflict):
            self.move("B/wiki/haus/alt.md", "B/wiki/x.md", "falsch")
        with self.assertRaises(vw.WriteConflict):
            self.move("B/wiki/fehlt.md", "B/wiki/x.md", "falsch")

    def test_names_with_a_space_at_the_edge(self):
        """So etwas entsteht im Finder schnell. Neu vergibt die App solche Namen nie, mit vorhandenen kommt sie zurecht."""
        make_vault(self.root, {"B/wiki/Rezepte /brot.md": "alt"})
        with self.assertRaises(ValueError):
            self.move("B/wiki/haus/alt.md", "B/wiki/Neu /alt.md")
        self.move("B/wiki/Rezepte /brot.md", "B/wiki/brot.md")
        with self.assertRaises(ValueError):
            self.move("B/wiki/brot.md", "B/wiki/Rezepte /brot.md")
        vw.move_file(self.root, "B/wiki/brot.md", "B/wiki/Rezepte /brot.md", self.fp("B/wiki/brot.md"), "B/wiki", known=True)
        vw.replace_file(self.root, "B/wiki/Rezepte /brot.md", b"neu", self.fp("B/wiki/Rezepte /brot.md"))
        self.assertEqual((self.root / "B/wiki/Rezepte /brot.md").read_text(), "neu")
        with self.assertRaises(ValueError):
            vw.create_file(self.root, "B/wiki/Rezepte /salat.md", b"x")
        vw.create_file(self.root, "B/wiki/Rezepte /salat.md", b"x", known=True)
        vw.move_to_trash(self.root, "B/wiki/Rezepte /salat.md", self.fp("B/wiki/Rezepte /salat.md"),
                         lambda p: (os.unlink(p) is None, ""))
        self.assertFalse((self.root / "B/wiki/Rezepte /salat.md").exists())

    def test_half_done_move_is_finished(self):
        """Riss die Verbindung zwischen den beiden Schritten ab, steht die Seite unter beiden Namen da."""
        with mock.patch.object(os, "unlink", side_effect=OSError(errno.EIO, "weg")), self.assertRaises(OSError):
            self.move("B/wiki/haus/alt.md", "B/wiki/x.md")
        self.assertTrue((self.root / "B/wiki/haus/alt.md").exists() and (self.root / "B/wiki/x.md").exists())
        self.move("B/wiki/haus/alt.md", "B/wiki/x.md")
        self.assertFalse((self.root / "B/wiki/haus/alt.md").exists())

    def test_leftovers_are_cleaned_up_by_the_next_write(self):
        real, folder = os.unlink, self.root / "B/wiki"
        with mock.patch.object(os, "unlink", side_effect=OSError(errno.EIO, "weg")):
            vw.create_file(self.root, "B/wiki/eins.md", b"1")     # die Seite ist da, nur der Rest blieb liegen
        self.assertEqual(len(list(folder.glob(".thebrain-*"))), 1)
        vw.create_file(self.root, "B/wiki/zwei.md", b"2")
        self.assertEqual((list(folder.glob(".thebrain-*")), os.unlink), ([], real))

    def test_leftovers_are_tidied_up_when_the_drive_is_back(self):
        folder, drive, asked = self.root / "B/wiki", Drive(self, self.root), []
        vw.create_file(self.root, "B/wiki/eins.md", b"1")
        last = len(drive.calls) - 1
        self.assertEqual(drive.calls[last][0], "unlink")
        for error in (errno.EIO, errno.ENOENT):      # abgerissen, ausgehängt
            drive.drop(last, error)
            vw.create_file(self.root, f"B/wiki/{error}.md", b"1")
            vw.tidy(lambda path: asked.append(path) or False)
            vw.tidy(lambda path: True)
            drive.back()
            self.assertEqual(len(list(folder.glob(".thebrain-*"))), 1)
            vw.tidy(lambda path: True)
            self.assertEqual(list(folder.glob(".thebrain-*")), [])
        self.assertEqual(set(asked), {os.fspath(folder)})
        self.assertEqual((folder / f"{errno.EIO}.md").read_bytes(), b"1")

    def test_works_without_hard_links(self):
        with mock.patch.object(os, "link", side_effect=OSError("geht hier nicht")):
            self.move("B/wiki/haus/alt.md", "B/wiki/x.md")
            vw.create_file(self.root, "B/post/brief.pdf", b"%PDF-1")
            with self.assertRaises(FileExistsError):
                vw.create_file(self.root, "B/post/brief.pdf", b"anderes")
        self.assertTrue((self.root / "B/wiki/x.md").exists())
        self.assertFalse((self.root / "B/wiki/haus/alt.md").exists())
        self.assertEqual({p.name: p.read_bytes() for p in (self.root / "B/post").iterdir()}, {"brief.pdf": b"%PDF-1"})

    def test_nothing_broken_without_hard_links(self):
        """Unter dem richtigen Namen steht entweder die ganze Datei oder gar nichts, auch wenn der Platz ausgeht."""
        with mock.patch.object(os, "link", side_effect=OSError(errno.ENOTSUP, "geht hier nicht")), \
                mock.patch.object(os, "replace", side_effect=OSError(errno.ENOSPC, "voll")), self.assertRaises(OSError):
            vw.create_file(self.root, "B/post/brief.pdf", b"%PDF-1")
        self.assertEqual(list((self.root / "B/post").iterdir()), [])

    def test_reserved_name_does_not_block_the_next_try(self):
        """Reißt die Verbindung genau dann ab, wenn nur der Name belegt ist, bleibt eine leere Datei liegen."""
        name, drive = self.root / "B/post/brief.pdf", Drive(self, self.root)
        with mock.patch.object(os, "link", side_effect=OSError(errno.ENOTSUP, "geht hier nicht")):
            for tidy, inside, after in ((False, b"", b"%PDF-1"), (True, b"", None), (True, b"von dir", b"von dir")):
                with self.subTest(tidy=tidy, inside=inside):
                    drive.drop(only=lambda path: os.path.exists(name), call="replace")
                    unlink = mock.patch.object(os, "unlink", side_effect=OSError(errno.EIO, "weg"))
                    with unlink, self.assertRaises(OSError):
                        vw.create_file(self.root, "B/post/brief.pdf", b"%PDF-1")
                    drive.back()
                    self.assertEqual(name.read_bytes(), b"")
                    name.write_bytes(inside)
                    vw.tidy(lambda path: True) if tidy else vw.create_file(self.root, "B/post/brief.pdf", b"%PDF-1")
                    self.assertEqual([p.read_bytes() for p in name.parent.iterdir()], [after] if after else [])
                    name.unlink(missing_ok=True)

    def test_two_at_once_never_overwrite_each_other(self):
        """Beide haben denselben Stand gelesen und schreiben im selben Moment. Einer muss es erfahren."""
        fp, real, both, results = self.fp("B/wiki/haus/alt.md"), vw.fingerprint, threading.Barrier(2), []

        def meet(path):
            found = real(path)
            try:
                both.wait(0.2)
            except threading.BrokenBarrierError:
                pass    # der andere wartet, bis er dran ist
            return found

        def write(text):
            try:
                vw.replace_file(self.root, "B/wiki/haus/alt.md", text, fp)
                results.append("ok")
            except vw.WriteConflict:
                results.append("konflikt")
        with mock.patch.object(vw, "fingerprint", meet):
            threads = [threading.Thread(target=write, args=(t,)) for t in (b"eins", b"zwei")]
            for t in threads:
                t.start()
            for t in threads:
                t.join(10)
        self.assertEqual(sorted(results), ["konflikt", "ok"])


if __name__ == "__main__":
    unittest.main()
