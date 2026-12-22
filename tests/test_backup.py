import errno
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from tests.helpers import Drive, make_vault
from thebrain import backup, vaultwrite


class Clock:
    """Feste Uhr: jeder Aufruf eine Sekunde später, unabhängig von der echten Zeit."""
    def __init__(self, start=datetime(2030, 1, 2, 3, 4, 5)):
        self.t = start

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(Path(root).rglob("*")) if p.is_file()}


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Tresor", {
            "a.md": "# A\n", "Projekt/b.md": "eins\nzwei\ndrei\n", "Projekt/bild.png": b"\x89PNG",
            "Projekt/doc.pdf": b"%PDF", ".obsidian/x.md": "nein", "Archiv/alt.md": "alt",
        })
        self.clock = Clock()
        self.exclude = [".obsidian/", "/Archiv/"]

    def make(self, folder="", reason="Test", **kw):
        return backup.create(self.home, "t", self.root, folder, reason, self.clock, exclude=self.exclude, **kw)

    def test_backup_copies_md_only(self):
        b = self.make()
        self.assertEqual(sorted(f["path"] for f in b["files"]), ["Projekt/b.md", "a.md"])
        d = backup.backup_dir(self.home, "t", b["id"])
        self.assertEqual((d / "dateien" / "Projekt" / "b.md").read_text(), "eins\nzwei\ndrei\n")
        info = json.loads((d / "inhalt.json").read_text(encoding="utf-8"))
        self.assertEqual(info["reason"], "Test")
        f = next(x for x in info["files"] if x["path"] == "a.md")
        self.assertEqual(set(f), {"path", "size", "mtime", "sha256"})
        self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(d / "dateien" / "a.md").st_mode), 0o600)
        # nur ein Unterordner
        b2 = self.make("Projekt")
        self.assertEqual([f["path"] for f in b2["files"]], ["Projekt/b.md"])
        self.assertEqual(backup.list_backups(self.home, "t")[0]["folder"], "Projekt")

    def test_backup_respects_exclude_and_symlinks(self):
        outside = Path(self.tmp.name) / "draussen"
        make_vault(outside, {"geheim.md": "x"})
        os.symlink(outside, self.root / "Verknuepft")
        os.symlink(outside / "geheim.md", self.root / "link.md")
        b = self.make()
        paths = [f["path"] for f in b["files"]]
        self.assertNotIn(".obsidian/x.md", paths)
        self.assertNotIn("Archiv/alt.md", paths)
        self.assertFalse(any("geheim" in p or p == "link.md" for p in paths))
        b = self.make(skip_files=["a.md"])  # z. B. der abgeleitete Katalog
        self.assertNotIn("a.md", [f["path"] for f in b["files"]])

    def test_backup_keeps_n(self):
        ids = [self.make(keep=3)["id"] for _ in range(5)]
        listed = [b["id"] for b in backup.list_backups(self.home, "t")]
        self.assertEqual(listed, list(reversed(ids[-3:])))  # neueste zuerst
        self.assertEqual(len(list((self.home / "sicherungen" / "t").iterdir())), 3)

    def test_the_new_one_is_never_removed(self):
        """Ging die Uhr einmal vor, heißen alte Sicherungen jünger als die von eben."""
        for _ in range(3):
            self.make(keep=3)
        self.clock.t = datetime(2020, 1, 1)
        made = self.make(keep=3)["id"]
        self.assertIn(made, [b["id"] for b in backup.list_backups(self.home, "t")])

    def test_removing_and_extra_data(self):
        a, b = self.make(keep=None)["id"], self.make(keep=None)["id"]
        for _ in range(12):
            self.make(keep=None)
        self.assertEqual(len(backup.list_backups(self.home, "t")), 14, "ohne keep wird nichts aufgeräumt")
        backup.save_extra(self.home, "t", b, {"dateien": {"x.pdf": [1, 2]}})
        self.assertEqual(backup.load_extra(self.home, "t", b), {"dateien": {"x.pdf": [1, 2]}})
        self.assertEqual(backup.load_extra(self.home, "t", a), {})
        d = backup.backup_dir(self.home, "t", b)
        self.assertEqual(stat.S_IMODE(os.stat(d / backup.EXTRA).st_mode), 0o600)
        backup.remove(self.home, "t", b)
        self.assertFalse(d.exists())
        backup.remove(self.home, "t", b)   # schon weg: kein Fehler
        backup.prune(self.home, "t", 2, spare=a)
        left = [x["id"] for x in backup.list_backups(self.home, "t")]
        self.assertEqual((len(left), a in left), (3, True))

    def test_only_the_wanted_folder_is_read(self):
        """Auf einem Netzlaufwerk kostet jede Datei Zeit. Ein Brain ist oft nur ein kleiner Teil des Ordners."""
        drive = Drive(self, self.root)
        self.make("Projekt")
        self.assertEqual([p for _, p in drive.calls if p.endswith("a.md") or "Archiv" in p], [])

    def test_never_half_a_backup(self):
        """Fällt das Laufwerk weg oder ist eine Seite unlesbar, gibt es keine Sicherung statt einer mit Lücken."""
        drive = Drive(self, self.root)
        self.make(keep=None)
        steps = len(drive.calls)
        for error in (errno.EIO, errno.ENOENT):
            for k in range(steps):
                drive.drop(k, error)
                with self.subTest(error=error, after=k), self.assertRaises(OSError):
                    self.make(keep=None)
        drive.drop(error=errno.EACCES, only=lambda p: p.endswith("b.md"), call="open")
        with self.assertRaisesRegex(OSError, "„Projekt/b.md“ ließ sich nicht sichern: Der Zugriff ist nicht erlaubt."):
            self.make(keep=None)
        self.assertEqual(len(backup.list_backups(self.home, "t")), 1)

    def test_names_with_a_space_at_the_edge(self):
        make_vault(self.root, {"Rezepte /brot.md": "alt"})
        b = self.make()
        self.assertEqual(backup.read_file(self.home, "t", b["id"], "Rezepte /brot.md"), b"alt")
        (self.root / "Rezepte /brot.md").write_text("neu")
        c = backup.compare(self.home, "t", b["id"], self.root, exclude=self.exclude)
        self.assertEqual([x["path"] for x in c["changed"]], ["Rezepte /brot.md"])
        got = backup.restore(self.home, "t", b["id"], self.root, {"Rezepte /brot.md": c["changed"][0]["fp"]}, self.clock)
        self.assertEqual(([r["status"] for r in got["results"]], (self.root / "Rezepte /brot.md").read_text()), (["ok"], "alt"))

    def test_same_second_gets_own_id(self):
        fixed = datetime(2030, 5, 6, 7, 8, 9)
        a = backup.create(self.home, "t", self.root, "", "x", lambda: fixed, exclude=self.exclude)
        b = backup.create(self.home, "t", self.root, "", "x", lambda: fixed, exclude=self.exclude)
        self.assertNotEqual(a["id"], b["id"])

    def test_backup_too_large(self):
        with self.assertRaises(backup.BackupTooLarge) as cm:
            self.make(limits=(5, 100))
        self.assertEqual(cm.exception.count, 2)
        self.assertGreater(cm.exception.size, 5)
        with self.assertRaises(backup.BackupTooLarge):
            self.make(limits=(10**9, 1))
        self.assertEqual(backup.list_backups(self.home, "t"), [])

    def test_compare_changed_new_missing(self):
        b = self.make()
        (self.root / "Projekt/b.md").write_text("eins\nZWEI\ndrei\n")
        (self.root / "a.md").unlink()
        (self.root / "neu.md").write_text("neu")
        c = backup.compare(self.home, "t", b["id"], self.root, exclude=self.exclude)
        self.assertEqual([x["path"] for x in c["changed"]], ["Projekt/b.md"])
        self.assertEqual(c["changed"][0]["fp"], vaultwrite.fingerprint(self.root / "Projekt/b.md"))
        self.assertEqual(c["missing"], ["a.md"])
        self.assertEqual(c["new"], ["neu.md"])
        self.assertEqual(c["same"], 0)

    def test_diff_lines(self):
        b = self.make()
        (self.root / "Projekt/b.md").write_text("eins\nZWEI\ndrei\nvier\n")
        d = backup.diff(self.home, "t", b["id"], self.root, "Projekt/b.md")
        ops = [(op, t) for op, t in d["lines"] if op != "@"]
        self.assertEqual(ops, [(" ", "eins"), ("-", "zwei"), ("+", "ZWEI"), (" ", "drei"), ("+", "vier")])
        with self.assertRaises(KeyError):
            backup.diff(self.home, "t", b["id"], self.root, "gibts/nicht.md")
        with self.assertRaises(ValueError):
            backup.diff(self.home, "t", "../x", self.root, "a.md")

    def test_diff_shows_lines_that_look_like_a_diff_header(self):
        """Seiten beginnen oft mit „---“. Fällt der Kopf weg, müssen auch diese Zeilen zu sehen sein."""
        note = self.root / "a.md"
        note.write_text("---\ntyp: thema\n---\nText\n", encoding="utf-8")
        b = backup.create(self.home, "t", self.root, "", "Test", self.clock)
        note.write_text("Text\n", encoding="utf-8")
        got = [(ln[0], ln[1]) for ln in backup.diff(self.home, "t", b["id"], self.root, "a.md")["lines"]]
        self.assertEqual(got[1:], [("-", "---"), ("-", "typ: thema"), ("-", "---"), (" ", "Text")])

    def test_restore_backs_up_first(self):
        b = self.make()
        (self.root / "Projekt/b.md").write_text("geändert")
        fp = vaultwrite.fingerprint(self.root / "Projekt/b.md")
        res = backup.restore(self.home, "t", b["id"], self.root, {"Projekt/b.md": fp}, self.clock)
        self.assertEqual(res["results"], [{"path": "Projekt/b.md", "status": "ok"}])
        self.assertEqual((self.root / "Projekt/b.md").read_text(), "eins\nzwei\ndrei\n")
        newest = backup.list_backups(self.home, "t")[0]
        self.assertEqual(newest["id"], res["backup"])
        self.assertIn("vor Zurückholen", newest["reason"])
        saved = backup.backup_dir(self.home, "t", newest["id"]) / "dateien" / "Projekt" / "b.md"
        self.assertEqual(saved.read_text(), "geändert")

    def test_restore_conflict_when_changed(self):
        b = self.make()
        (self.root / "Projekt/b.md").write_text("geändert")
        fp = vaultwrite.fingerprint(self.root / "Projekt/b.md")
        (self.root / "Projekt/b.md").write_text("noch mal geändert, länger")
        res = backup.restore(self.home, "t", b["id"], self.root, {"Projekt/b.md": fp}, self.clock)
        self.assertEqual(res["results"][0]["status"], "konflikt")
        self.assertEqual((self.root / "Projekt/b.md").read_text(), "noch mal geändert, länger")

    def test_restore_recreates_missing(self):
        b = self.make()
        (self.root / "a.md").unlink()
        res = backup.restore(self.home, "t", b["id"], self.root, {"a.md": None}, self.clock)
        self.assertEqual(res["results"], [{"path": "a.md", "status": "ok"}])
        self.assertEqual((self.root / "a.md").read_text(), "# A\n")
        # inzwischen wieder da: Konflikt, nichts überschrieben
        (self.root / "a.md").write_text("anders")
        res = backup.restore(self.home, "t", b["id"], self.root, {"a.md": None}, self.clock)
        self.assertEqual(res["results"][0]["status"], "konflikt")
        self.assertEqual((self.root / "a.md").read_text(), "anders")

    def test_restore_never_deletes_new(self):
        b = self.make()
        (self.root / "neu.md").write_text("neu")
        with self.assertRaises(KeyError):
            backup.restore(self.home, "t", b["id"], self.root, {"neu.md": None}, self.clock)
        self.assertTrue((self.root / "neu.md").exists())

    def test_restore_checks_backup_content(self):
        b = self.make()
        (self.root / "a.md").write_text("x")
        fp = vaultwrite.fingerprint(self.root / "a.md")
        (backup.backup_dir(self.home, "t", b["id"]) / "dateien" / "a.md").write_text("manipuliert")
        res = backup.restore(self.home, "t", b["id"], self.root, {"a.md": fp}, self.clock)
        self.assertEqual(res["results"][0]["status"], "fehler")
        self.assertEqual((self.root / "a.md").read_text(), "x")

    def test_create_single(self):
        b = backup.create_single(self.home, "t", self.root, "Projekt/b.md", "vor Wiedervorlage", self.clock)
        self.assertEqual([f["path"] for f in b["files"]], ["Projekt/b.md"])
        self.assertTrue(b["single"])
        (self.root / "neu.md").write_text("neu")
        c = backup.compare(self.home, "t", b["id"], self.root, exclude=self.exclude)
        self.assertEqual(c["new"], [])  # Einzelsicherung: keine „neuen“ Dateien

    def test_backup_outside_vault(self):
        before = tree(self.root)
        self.make()
        self.assertEqual(tree(self.root), before)
        with self.assertRaises(ValueError):
            backup.create(self.root / "appdaten", "t", self.root, "", "x", self.clock)
        self.assertFalse((self.root / "appdaten").exists())


if __name__ == "__main__":
    unittest.main()
