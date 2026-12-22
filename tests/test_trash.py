"""Löschliste: vorgemerkte Seiten nach Bestätigung in den Papierkorb (mit Sicherung, Zurücknehmen)."""
import errno
import inspect
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from tests.helpers import Drive, make_vault
from thebrain import backup, comments, config, laufwerk, state, trash, vaultwrite
from thebrain.indexer import run_index

FAKE = str(Path(__file__).resolve().parent / "fake_trash.py")
FIXED = lambda: datetime(2026, 1, 15, 10, 30, 0)  # feste Uhr für Sicherungen


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class TrashBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.bin = base / "papierkorb"
        self.root = make_vault(base / "T", {
            "A/Weg.md": "# Weg\n\n![[nur-hier.png]] ![[geteilt.png]]\n",
            "A/Zwei.md": "# Zwei\n\nText\n",
            "B/Bleibt.md": "# Bleibt\n\n[[Weg]] und ![[geteilt.png]]\n",
            "B/Ohne.md": "# Ohne\n",
            "A/nur-hier.png": b"\x89PNG-a",
            "A/geteilt.png": b"\x89PNG-b",
            "Kommentare/Weg.md": "---\ntyp: kommentare\n---\n",
        })
        self.vid = config.add_vault(self.home, self.root).id
        run_index(self.home, self.vid)
        os.environ["FAKE_TRASH_DIR"] = str(self.bin)
        os.environ.pop("FAKE_TRASH_FAIL", None)
        self.runner = trash.helper_runner({"THEBRAIN_TRASH_HELPER": FAKE})
        trash._UNDO.clear()

    def tearDown(self):
        os.environ.pop("FAKE_TRASH_DIR", None)
        os.environ.pop("FAKE_TRASH_FAIL", None)
        self.tmp.cleanup()

    def mark(self, *ids):
        state.save(self.home, {"trash_marks": {self.vid: list(ids)}})

    def preview(self, *ids):
        return trash.candidates(self.home, self.vid, list(ids))

    def expected(self, prev, attachments=False):
        exp = {n["path"]: n["fp"] for n in prev["notes"]}
        if attachments:
            exp.update({a["path"]: a["fp"] for a in prev["attachments"]})
        return exp

    def remove(self, ids, attachments=False, expected=None, runner="default", clock=None):
        prev = self.preview(*ids)
        return trash.remove(self.home, self.vid, list(ids), attachments,
                            self.expected(prev, attachments) if expected is None else expected,
                            self.runner if runner == "default" else runner, FIXED, clock or Clock())


class CandidateTests(TrashBase):
    def test_candidates_columns_and_incoming(self):
        prev = self.preview("A/Weg", "A/Zwei")
        notes = {n["id"]: n for n in prev["notes"]}
        self.assertEqual(notes["A/Weg"]["incoming"], 1)  # B/Bleibt verweist darauf
        self.assertEqual(notes["A/Zwei"]["incoming"], 0)
        self.assertEqual(notes["A/Weg"]["folder"], "A")
        self.assertEqual(notes["A/Weg"]["size"], len((self.root / "A/Weg.md").read_bytes()))
        self.assertIn("mtime", notes["A/Weg"])
        self.assertEqual(prev["dangling"], 1)
        self.assertEqual(prev["total_size"], sum(n["size"] for n in prev["notes"]))

    def test_attachments_only_when_exclusive(self):
        prev = self.preview("A/Weg")
        self.assertEqual([a["path"] for a in prev["attachments"]], ["A/nur-hier.png"])  # geteilt.png nicht
        # werden beide Notizen gewählt, die geteilt.png einbinden, ist auch geteilt.png nur hier
        prev = self.preview("A/Weg", "B/Bleibt")
        self.assertEqual([a["path"] for a in prev["attachments"]], ["A/geteilt.png", "A/nur-hier.png"])

    def test_a_deleted_page_in_the_waste_of_the_nas_does_not_keep_an_attachment(self):
        make_vault(self.root, {"#recycle/A/Alt.md": "![[nur-hier.png]]\n"})
        self.assertEqual([a["path"] for a in self.preview("A/Weg")["attachments"]], ["A/nur-hier.png"])


class RemoveTests(TrashBase):
    def test_remove_backs_up_first(self):
        self.mark("A/Weg")
        r = self.remove(["A/Weg"])
        self.assertEqual([x["status"] for x in r["results"]], ["deleted"])
        self.assertFalse((self.root / "A/Weg.md").exists())
        self.assertTrue((self.bin / "Weg.md").exists())  # im Papierkorb, nicht weg
        info = backup.info(self.home, self.vid, r["backup"])
        self.assertEqual(info["reason"], trash.REASON)
        self.assertEqual([f["path"] for f in info["files"]], ["A/Weg.md"])
        self.assertTrue((self.root / "A/nur-hier.png").exists())  # Anhänge nur auf Wunsch

    def test_backup_failure_removes_nothing(self):
        self.mark("A/Weg")
        orig = backup.create_files
        backup.create_files = lambda *a, **k: (_ for _ in ()).throw(OSError("voll"))
        try:
            with self.assertRaises(OSError):
                self.remove(["A/Weg"])
        finally:
            backup.create_files = orig
        self.assertTrue((self.root / "A/Weg.md").exists())

    def test_remove_skips_changed_fingerprint(self):
        self.mark("A/Weg", "A/Zwei")
        prev = self.preview("A/Weg", "A/Zwei")
        (self.root / "A/Weg.md").write_text("# Weg\n\ngeändert\n", encoding="utf-8")
        r = trash.remove(self.home, self.vid, ["A/Weg", "A/Zwei"], False, self.expected(prev), self.runner, FIXED, Clock())
        st = {x["path"]: x["status"] for x in r["results"]}
        self.assertEqual(st, {"A/Weg.md": "changed", "A/Zwei.md": "deleted"})
        self.assertTrue((self.root / "A/Weg.md").exists())

    def test_remove_requires_mark(self):
        self.mark("A/Zwei")
        r = self.remove(["A/Weg"])
        self.assertEqual(r["results"][0]["status"], "unmarked")
        self.assertTrue((self.root / "A/Weg.md").exists())
        self.assertEqual(r["deleted"], 0)
        self.assertEqual(r["backup"], "")

    def test_remove_without_confirmation_fp_refused(self):
        self.mark("A/Weg")
        r = self.remove(["A/Weg"], expected={})
        self.assertEqual(r["results"][0]["status"], "changed")
        self.assertTrue((self.root / "A/Weg.md").exists())

    def test_remove_without_helper_refused(self):
        self.mark("A/Weg")
        with self.assertRaises(trash.TrashError):
            self.remove(["A/Weg"], runner=None)
        self.assertTrue((self.root / "A/Weg.md").exists())
        self.assertIsNone(trash.helper_runner({}))
        self.assertIsNone(trash.helper_runner({"THEBRAIN_TRASH_HELPER": "relativ/pfad"}))

    def test_helper_error_reported(self):
        self.mark("A/Weg")
        os.environ["FAKE_TRASH_FAIL"] = "1"
        r = self.remove(["A/Weg"])
        self.assertEqual(r["results"][0]["status"], "error")
        self.assertIn("Papierkorb", r["results"][0]["message"])
        self.assertTrue((self.root / "A/Weg.md").exists())

    def test_attachments_with_flag(self):
        self.mark("A/Weg")
        r = self.remove(["A/Weg"], attachments=True)
        self.assertFalse((self.root / "A/nur-hier.png").exists())
        self.assertTrue((self.root / "A/geteilt.png").exists())
        self.assertIn("A/nur-hier.png", [f["path"] for f in backup.info(self.home, self.vid, r["backup"])["files"]])

    def test_marks_cleared_after_remove(self):
        self.mark("A/Weg", "A/Zwei", "B/Ohne")
        self.remove(["A/Weg"])
        self.assertEqual(state.load(self.home)["trash_marks"][self.vid], ["A/Zwei", "B/Ohne"])

    def test_comments_stay(self):
        self.mark("A/Weg")
        self.remove(["A/Weg"])
        self.assertTrue((self.root / "Kommentare/Weg.md").exists())
        self.assertTrue((self.root / "B/Bleibt.md").read_text(encoding="utf-8").startswith("# Bleibt"))  # unverändert


class MoveToTrashTests(TrashBase):
    def fp(self, rel):
        return vaultwrite.fingerprint(self.root / rel)

    def test_remove_rejects_outside_vault_symlink_folder(self):
        outside = Path(self.tmp.name) / "draussen.md"
        outside.write_text("x", encoding="utf-8")
        (self.root / "link.md").symlink_to(outside)
        (self.root / "Ordner").symlink_to(Path(self.tmp.name), target_is_directory=True)
        for rel in ("../draussen.md", "/etc/passwd", "link.md", "Ordner/draussen.md", "A", "B/"):
            with self.assertRaises((ValueError, FileNotFoundError), msg=rel):
                vaultwrite.move_to_trash(self.root, rel, "x", self.runner)
        self.assertTrue(outside.exists())
        self.assertTrue((self.root / "A").is_dir())

    def test_remove_rejects_comment_dir(self):
        rel = "Kommentare/Weg.md"
        with self.assertRaises(ValueError):
            vaultwrite.move_to_trash(self.root, rel, self.fp(rel), self.runner, protected=("Kommentare",))
        self.assertTrue((self.root / rel).exists())

    def test_rejects_hidden_and_other_types(self):
        make_vault(self.root, {".claude/x.md": "x", "A/daten.json": "{}"})
        for rel in (".claude/x.md", "A/daten.json"):
            with self.assertRaises(ValueError, msg=rel):
                vaultwrite.move_to_trash(self.root, rel, self.fp(rel), self.runner)

    def test_wrong_fingerprint_conflict(self):
        with self.assertRaises(vaultwrite.WriteConflict):
            vaultwrite.move_to_trash(self.root, "A/Zwei.md", "falsch", self.runner)
        self.assertTrue((self.root / "A/Zwei.md").exists())

    def test_helper_must_really_move(self):
        with self.assertRaises(OSError):  # Hilfsprogramm meldet ok, Datei liegt aber noch da
            vaultwrite.move_to_trash(self.root, "A/Zwei.md", self.fp("A/Zwei.md"), lambda p: (True, ""))
        self.assertTrue((self.root / "A/Zwei.md").exists())

    def test_no_unlink_on_vault_files(self):
        # Es gibt keinen Weg, der eine Tresor-Datei endgültig löscht: nur der Papierkorb über die Hülle
        bad = re.compile(r"\b(unlink|os\.remove|rmtree|rmdir|shutil\.move)\b")
        self.assertIsNone(bad.search(inspect.getsource(trash)), "trash.py")
        self.assertIsNone(bad.search(inspect.getsource(vaultwrite.move_to_trash)), "move_to_trash")


class NoTrashThereTests(TrashBase):
    """Laufwerke im Netz haben meist keinen Papierkorb: Dann kommt eine Kopie in den des Macs, erst danach geht die Datei."""

    REL = "A/Zwei.md"

    def setUp(self):
        super().setUp()
        self.file = self.root / self.REL
        self.fp = vaultwrite.fingerprint(self.file)
        self.asked = []

    def helper(self, accept=lambda p: True, then=lambda: None):
        """Nimmt nur Dateien an, die nicht im eingebundenen Ordner liegen."""
        def ask(path):
            self.asked.append(path)
            if Path(path).is_relative_to(self.root) or not accept(path):
                return False, "Das Laufwerk hat keinen Papierkorb."
            self.bin.mkdir(exist_ok=True)
            Path(path).rename(self.bin / Path(path).name)
            then()
            return True, ""
        return ask

    def move(self, helper):
        vaultwrite.move_to_trash(self.root, self.REL, self.fp, helper)

    def test_goes_to_the_trash_of_the_mac(self):
        content, changed = self.file.read_bytes(), self.file.stat().st_mtime_ns
        self.move(self.helper())
        self.assertFalse(self.file.exists())
        found = self.bin / "Zwei.md"
        self.assertEqual((found.read_bytes(), found.stat().st_mtime_ns), (content, changed))
        self.assertEqual(self.asked[0], str(self.file))
        self.assertFalse(Path(self.asked[1]).parent.exists(), "der Platz für die Kopie ist wieder weg")

    def test_stays_if_the_mac_does_not_take_it_either(self):
        with self.assertRaisesRegex(OSError, "keinen Papierkorb"):
            self.move(self.helper(accept=lambda p: False))
        self.assertTrue(self.file.exists())
        self.assertFalse(Path(self.asked[1]).parent.exists())

    def test_stays_if_the_copy_is_not_really_gone(self):
        with self.assertRaises(OSError):
            self.move(lambda p: (not Path(p).is_relative_to(self.root), ""))
        self.assertTrue(self.file.exists())

    def test_stays_if_someone_changes_it_meanwhile(self):
        with self.assertRaises(vaultwrite.WriteConflict):
            self.move(self.helper(then=lambda: self.file.write_text("# Zwei\n\nneu\n", encoding="utf-8")))
        self.assertEqual(self.file.read_text(encoding="utf-8"), "# Zwei\n\nneu\n")

    def test_whole_way_and_back(self):
        self.mark("A/Zwei")
        self.runner = self.helper()
        with mock.patch.object(trash, "helper_runner", lambda env=None: self.runner):
            seen = {n["path"]: n["fp"] for n in self.preview("A/Zwei")["notes"]}
            done = trash.remove(self.home, self.vid, ["A/Zwei"], False, seen, self.runner, FIXED, Clock())
        self.assertEqual([r["status"] for r in done["results"]], ["deleted"])
        self.assertFalse(self.file.exists())
        trash.undo(self.home, self.vid, done["undo"], Clock())
        self.assertTrue(self.file.exists())


class ReviewFixTests(TrashBase):
    def test_attachment_used_by_excluded_note_stays(self):
        # Review 1: Notiz in einem ausgeschlossenen Ordner bindet den Anhang auch ein -> nicht „nur hier“
        make_vault(self.root, {"Archiv/Alt.md": "# Alt\n\n![[nur-hier.png]]\n"})
        config.update_vault(self.home, self.vid,
                            {"exclude": list(config.get_vault(self.home, self.vid).exclude) + ["/Archiv/"]})
        run_index(self.home, self.vid)
        self.assertEqual(self.preview("A/Weg")["attachments"], [])

    def test_attachment_used_by_canvas_or_html_img_stays(self):
        make_vault(self.root, {"Board.canvas": '{"nodes":[{"type":"file","file":"A/nur-hier.png"}]}'})
        self.assertEqual(self.preview("A/Weg")["attachments"], [])

    def test_attachment_stays_while_something_cannot_be_read(self):
        """In dem, was sich nicht lesen lässt, könnte der Anhang stehen."""
        drive = Drive(self, self.root)
        self.assertEqual([a["path"] for a in self.preview("A/Weg")["attachments"]], ["A/nur-hier.png"])
        for call, path in (("scandir", "/B"), ("open", "/B/Ohne.md")):
            with self.subTest(call):
                drive.drop(error=errno.EACCES, only=lambda p, end=path: p.endswith(end), call=call)
                self.assertEqual(self.preview("A/Weg")["attachments"], [])

    def test_attachment_used_by_unindexed_new_note_stays(self):
        make_vault(self.root, {"C/Neu.md": '# Neu\n\n<img src="A/nur-hier.png">\n'})  # noch nicht eingelesen
        self.assertEqual(self.preview("A/Weg")["attachments"], [])

    def test_state_save_error_after_move_keeps_result_and_undo(self):
        # Review 2: Fehler beim Aufheben der Vormerkung nach dem Verschieben darf das Ergebnis nicht verschlucken
        self.mark("A/Weg")
        orig = state.unmark_trash
        def boom(*a, **k):
            raise OSError("Platte voll")
        state.unmark_trash = boom
        try:
            r = self.remove(["A/Weg"])
        finally:
            state.unmark_trash = orig
        self.assertEqual(r["deleted"], 1)
        self.assertTrue(r["undo"])
        self.assertTrue(r.get("warning"))

    def test_undo_remarks_only_restored_note_paths(self):
        # Review 4: neue Notiz am alten Platz wird nicht vorgemerkt, nur weil ein Anhang zurückkam
        self.mark("A/Weg")
        os.rename(self.root / "A/nur-hier.png", self.root / "A/Weg.png")
        (self.root / "A/Weg.md").write_text("# Weg\n\n![[Weg.png]]\n", encoding="utf-8")
        run_index(self.home, self.vid)
        clock = Clock()
        r = self.remove(["A/Weg"], attachments=True, clock=clock)
        self.assertEqual(r["deleted"], 2)
        (self.root / "A/Weg.md").write_text("# Ganz neu\n", encoding="utf-8")
        trash.undo(self.home, self.vid, r["undo"], clock)
        self.assertTrue((self.root / "A/Weg.png").exists())
        self.assertEqual(state.load(self.home)["trash_marks"].get(self.vid, []), [])


class UndoTests(TrashBase):
    def test_undo_restores_when_free(self):
        self.mark("A/Weg")
        clock = Clock()
        r = self.remove(["A/Weg"], attachments=True, clock=clock)
        self.assertTrue(r["undo"])
        clock.t += 299
        u = trash.undo(self.home, self.vid, r["undo"], clock)
        self.assertEqual(sorted(x["status"] for x in u["results"]), ["restored", "restored"])
        self.assertEqual((self.root / "A/Weg.md").read_text(encoding="utf-8").splitlines()[0], "# Weg")
        self.assertTrue((self.root / "A/nur-hier.png").exists())
        self.assertEqual(state.load(self.home)["trash_marks"][self.vid], ["A/Weg"])  # wieder vorgemerkt
        with self.assertRaises(trash.TrashError):  # nur einmal
            trash.undo(self.home, self.vid, r["undo"], clock)

    def test_names_with_a_space_at_the_edge_come_back(self):
        make_vault(self.root, {"A /Rand.md": "# Rand\n"})
        run_index(self.home, self.vid)
        self.mark("A /Rand")
        res = self.remove(["A /Rand"])
        self.assertEqual([r["status"] for r in res["results"]], ["deleted"])
        back = trash.undo(self.home, self.vid, res["undo"], Clock())
        self.assertEqual([r["status"] for r in back["results"]], ["restored"])

    def test_errors_are_sentences(self):
        self.mark("A/Weg")
        prev = self.preview("A/Weg")
        gone = mock.Mock(side_effect=OSError(errno.ETIMEDOUT, "timed out"))
        res = self.remove(["A/Weg"], expected=self.expected(prev), runner=gone)
        self.assertEqual([r["message"] for r in res["results"]], [laufwerk.AWAY])

    def test_undo_refuses_when_path_taken(self):
        self.mark("A/Weg")
        clock = Clock()
        r = self.remove(["A/Weg"], clock=clock)
        (self.root / "A/Weg.md").write_text("neu", encoding="utf-8")
        u = trash.undo(self.home, self.vid, r["undo"], clock)
        self.assertEqual(u["results"][0]["status"], "taken")
        self.assertEqual((self.root / "A/Weg.md").read_text(encoding="utf-8"), "neu")  # nie überschreiben

    def test_undo_expired_fixed_clock(self):
        self.mark("A/Weg")
        clock = Clock()
        r = self.remove(["A/Weg"], clock=clock)
        clock.t += trash.UNDO_SECONDS + 1
        with self.assertRaises(trash.TrashError):
            trash.undo(self.home, self.vid, r["undo"], clock)
        self.assertFalse((self.root / "A/Weg.md").exists())

    def test_undo_other_vault_refused(self):
        self.mark("A/Weg")
        r = self.remove(["A/Weg"])
        with self.assertRaises(trash.TrashError):
            trash.undo(self.home, "anderer", r["undo"], Clock())


class ProtectedAndCommentTests(TrashBase):
    def add_comment(self, note_rel, text="Bitte prüfen"):
        note = (self.root / note_rel).read_text(encoding="utf-8")
        _, fp = comments.load(self.root, "Kommentare", note_rel)
        comments.add(self.root, "Kommentare", note_rel, note, "", None, None, text, FIXED(), fp)

    def test_rules_overviews_and_core_pages_are_protected(self):
        make_vault(self.root, {"A/CLAUDE.md": "@AGENTS.md\n", "B/wiki/Log.md": "# Log\n", "B/wiki/thema/log.md": "# Thema\n"})
        run_index(self.home, self.vid)
        ids = ["A/CLAUDE", "B/wiki/Log", "B/wiki/thema/log"]
        self.mark(*ids)
        prev = self.preview(*ids)
        self.assertEqual([n["protected"] for n in prev["notes"]], [True, True, False])
        r = trash.remove(self.home, self.vid, ids, False, self.expected(prev), self.runner, FIXED, Clock())
        self.assertEqual([x["status"] for x in r["results"]], ["protected", "protected", "deleted"])
        self.assertTrue((self.root / "A/CLAUDE.md").exists())
        self.assertTrue((self.root / "B/wiki/Log.md").exists())

    def test_open_corrections_are_dismissed_and_come_back(self):
        self.add_comment("A/Zwei.md")
        self.add_comment("A/Zwei.md", "Zweiter")
        self.mark("A/Zwei")
        prev = self.preview("A/Zwei")
        self.assertEqual((prev["notes"][0]["comments_open"], prev["comments_open"]), (2, 2))
        clock = Clock()
        r = trash.remove(self.home, self.vid, ["A/Zwei"], False, self.expected(prev), self.runner, FIXED, clock)
        self.assertEqual(r["comments_dismissed"], 2)
        f, _ = comments.load(self.root, "Kommentare", "A/Zwei.md")
        self.assertEqual({c.status for c in f.comments}, {"verworfen"})
        u = trash.undo(self.home, self.vid, r["undo"], clock)
        self.assertEqual(u["comments_reopened"], 2)
        f, _ = comments.load(self.root, "Kommentare", "A/Zwei.md")
        self.assertEqual({c.status for c in f.comments}, {"offen"})


if __name__ == "__main__":
    unittest.main()
