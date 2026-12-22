import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from tests.helpers import Clock, make_vault
from thebrain import backup, comments, revise, vorschlag
from thebrain import vaultwrite as vw

NOTE = ("---\ntitel: Haus\naktualisiert: 2029-01-01\n---\n# Haus\n\nDas Haus hat drei Zimmer.\n\n"
        "## Zustand\nDer Zustand „Klassifiziert“ gilt weiter.\nSiehe [[Garten]].\n")


def ch(a, b, t):
    return {"von_zeile": a, "bis_zeile": b, "text": t}


class ApplyChangesTests(unittest.TestCase):
    def test_apply_changes_replace_insert_delete(self):
        raw = NOTE.encode("utf-8")
        new = revise.apply_changes(raw, [ch(7, 7, "Das Haus hat vier Zimmer."), ch(10, 9, "Neu eingefügt."),
                                         ch(11, 11, "")]).decode("utf-8")
        lines = new.split("\n")
        self.assertEqual(lines[6], "Das Haus hat vier Zimmer.")
        self.assertEqual(lines[9:11], ["Neu eingefügt.", "Der Zustand „Klassifiziert“ gilt weiter."])
        self.assertNotIn("[[Garten]]", new)
        self.assertTrue(new.startswith("---\ntitel: Haus\naktualisiert: 2029-01-01\n---\n"))
        # Kopf-Feld ändern ist erlaubt, ans Ende anhängen auch
        new = revise.apply_changes(raw, [ch(3, 3, "aktualisiert: 2030-01-02"), ch(12, 11, "Ende.")]).decode("utf-8")
        self.assertIn("aktualisiert: 2030-01-02\n---\n", new)
        self.assertTrue(new.endswith("Siehe [[Garten]].\nEnde.\n"))

    def test_apply_changes_bottom_up_keeps_crlf_bom(self):
        raw = b"\xef\xbb\xbf" + NOTE.replace("\n", "\r\n").encode("utf-8")
        new = revise.apply_changes(raw, [ch(5, 5, "# Haus am See"), ch(7, 7, "Zeile A\nZeile B"), ch(11, 11, "Ende")])
        self.assertTrue(new.startswith(b"\xef\xbb\xbf---\r\n"))
        text = new[3:].decode("utf-8")
        self.assertNotIn("\n", text.replace("\r\n", ""))
        self.assertIn("# Haus am See\r\n\r\nZeile A\r\nZeile B\r\n", text)
        self.assertTrue(text.endswith("Ende\r\n"))
        no_end = b"# A\nalt"
        self.assertEqual(revise.apply_changes(no_end, [ch(2, 2, "neu")]), b"# A\nneu")

    def test_apply_changes_rejects_overlap_range_count(self):
        raw = NOTE.encode("utf-8")
        bad = [
            [],
            [ch(7, 8, "x"), ch(8, 9, "y")],             # überschneidet sich
            [ch(7, 9, "x"), ch(9, 8, "y")],             # Einfügung mitten in einer Ersetzung
            [ch(10, 9, "a"), ch(10, 9, "b")],           # zwei Einfügungen an derselben Stelle
            [ch(0, 1, "x")], [ch(5, 40, "x")], [ch(14, 13, "x")], [ch(7, 5, "x")],
            [ch(7, 7, "x")] * 11,
            [{"von_zeile": True, "bis_zeile": 1, "text": "x"}], [{"von_zeile": 1}], ["x"],
            [ch(7, 6, "  ")],                           # leere Einfügung
            [ch(7, 7, "x" * (revise.CHANGE_TEXT_MAX + 1))],
        ]
        for changes in bad:
            with self.assertRaises(revise.RevisionError, msg=repr(changes)[:80]):
                revise.apply_changes(raw, changes)
        ok = revise.apply_changes(raw, [ch(7, 7, "x"), ch(8, 7, "davor"), ch(9, 9, "y")])  # angrenzend ist erlaubt
        self.assertIn(b"x\ndavor\n\ny\n", ok)

    def test_apply_changes_keeps_header_fences(self):
        raw = NOTE.encode("utf-8")
        for changes in ([ch(1, 1, "titel: x")], [ch(4, 4, "x")], [ch(3, 5, "x")], [ch(1, 0, "vor dem Kopf")],
                        [ch(2, 2, "titel: x\n---\nmehr")], [ch(3, 2, "...")]):
            with self.assertRaises(revise.RevisionError, msg=repr(changes)):
                revise.apply_changes(raw, changes)
        with self.assertRaises(revise.RevisionError):  # ohne Kopf keinen anlegen
            revise.apply_changes(b"# A\ntext\n", [ch(1, 0, "---\ntitel: x\n---")])
        self.assertEqual(revise.apply_changes(b"# A\ntext\n", [ch(2, 2, "---")]), b"# A\n---\n")


class ReviseTests(unittest.TestCase):
    """Vorschlag und Übernehmen, Claude ist hier eine einfache Funktion."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(vorschlag.forget_all)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Ordner", {"wiki/Haus.md": NOTE, "AGENTS.md": "Regel eins", "CLAUDE.md": "@AGENTS.md\n"})
        self.file = self.root / "wiki/Haus.md"
        self.clock = Clock()
        self.k1 = self.comment("drei Zimmer", 7, "Es sind vier Zimmer.")
        self.k2 = self.comment("Klassifiziert", 10, "Zustand entfällt laut Folie.")
        self.asked = []

    def comment(self, quote, line, text):
        fp = comments.load(self.root, "Kommentare", "wiki/Haus.md")[1]
        return comments.add(self.root, "Kommentare", "wiki/Haus.md", NOTE, quote, line, None, text, self.clock(),
                            fp)["comment"]["id"]

    def propose(self, changes, done=(), skipped=(), ids=None, extra=""):
        def ask(prompt, schema, system, cwd):
            self.asked.append((prompt, schema, system, cwd))
            return {"aenderungen": changes, "erledigt": list(done), "nicht_umgesetzt": list(skipped), "hinweis": "Gut."}
        return revise.propose(self.home, "v", self.root, "wiki/Haus.md", "Kommentare",
                              ids if ids is not None else [self.k1, self.k2], extra, ["Garten"], ask, self.clock)

    def accept(self, pid):
        return revise.accept(self.home, "v", self.root, pid, self.clock)

    def status_of(self):
        return {c["id"]: c["status"] for c in comments.list_for(self.root, "Kommentare", "wiki/Haus.md", NOTE)["comments"]}

    def test_shows_before_and_after_without_writing(self):
        before = self.file.read_bytes()
        r = self.propose([ch(7, 7, "Das Haus hat vier Zimmer.")], [self.k1, "k-ffff"],
                         [{"id": self.k2, "grund": "Folie fehlt."}, {"id": "k-eeee", "grund": "?"}], extra="Bitte  knapp.")
        self.assertEqual(self.file.read_bytes(), before)
        self.assertIn(["+", "Das Haus hat vier Zimmer.", [[13, 17]]], r["diff"])
        self.assertIn(["-", "Das Haus hat drei Zimmer.", [[13, 17]]], r["diff"])
        self.assertEqual(r["erledigt"], [self.k1])
        self.assertEqual(r["nicht_umgesetzt"], [{"id": self.k2, "grund": "Folie fehlt."}])
        prompt, schema, _, cwd = self.asked[0]
        for part in ("Regel eins", self.k1, "> drei Zimmer", "Es sind vier Zimmer.", "Bitte knapp.", "- Garten",
                     "   7| Das Haus hat drei Zimmer."):
            self.assertIn(part, prompt)
        self.assertIn("aenderungen", schema["properties"])
        self.assertEqual(cwd, self.root / "wiki")

    def test_accept_saves_writes_and_marks_done(self):
        pid = self.propose([ch(7, 7, "Das Haus hat vier Zimmer.")], [self.k1])["id"]
        r = self.accept(pid)
        self.assertIn("vier Zimmer", self.file.read_text(encoding="utf-8"))
        self.assertEqual((r["path"], r["fp"], r["done"]), ("wiki/Haus.md", vw.fingerprint(self.file), [self.k1]))
        self.assertEqual(self.status_of(), {self.k1: "erledigt", self.k2: "offen"})
        self.assertEqual(backup.info(self.home, "v", r["backup"])["reason"], "vor Korrektur")
        with self.assertRaises(vorschlag.ProposalGone):  # nur einmal
            self.accept(pid)

    def test_bad_answers_change_nothing(self):
        before = self.file.read_bytes()
        for changes in ([ch(1, 1, "x")], [ch(7, 99, "x")], "x"):
            with self.assertRaises(revise.RevisionError):
                self.propose(changes)
        self.assertEqual(self.file.read_bytes(), before)

    def test_no_change_needed(self):
        r = self.propose([], [], [{"id": self.k1, "grund": "Steht schon da."}])
        self.assertEqual((r["id"], r["diff"], r["nicht_umgesetzt"][0]["grund"]), (None, [], "Steht schon da."))

    def test_only_open_and_known_corrections(self):
        with self.assertRaises(revise.RevisionError):
            self.propose([], ids=["k-0000"])
        comments.mark_done(self.root, "Kommentare", "wiki/Haus.md", [self.k1], self.clock())
        self.propose([], ids=[self.k1, self.k2])
        self.assertNotIn("vier Zimmer", self.asked[-1][0])

    def test_page_changed_meanwhile(self):
        pid = self.propose([ch(7, 7, "Das Haus hat vier Zimmer.")], [self.k1])["id"]
        self.file.write_text(NOTE + "\nVon Hand ergänzt.\n", encoding="utf-8")
        with self.assertRaises(vw.WriteConflict):
            self.accept(pid)
        self.assertIn("Von Hand ergänzt.", self.file.read_text(encoding="utf-8"))
        self.assertEqual(self.status_of()[self.k1], "offen")

    def test_expires_after_half_an_hour(self):
        pid = self.propose([ch(7, 7, "x")])["id"]
        self.clock.forward(minutes=31)
        with self.assertRaises(vorschlag.ProposalGone):
            self.accept(pid)

    def test_unreadable_corrections_file_does_not_undo_the_change(self):
        pid = self.propose([ch(7, 7, "Das Haus hat vier Zimmer.")], [self.k1])["id"]
        (self.root / "Kommentare/wiki/Haus.md").write_text("ohne Kopf", encoding="utf-8")
        r = self.accept(pid)
        self.assertIn("vier Zimmer", self.file.read_text(encoding="utf-8"))
        self.assertEqual(r["done"], [])
        self.assertIn("nicht als erledigt markiert", r["hint"])


if __name__ == "__main__":
    unittest.main()
