import hashlib
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from tests.helpers import make_vault
from thebrain import comments, vaultwrite

NOW = datetime(2030, 1, 2, 9, 5)  # fest, nie die echte Uhr
NOTE = ("---\ntitel: Haus\n---\n# Haus\n\nDas Haus hat **drei** Zimmer und einen [[Garten]].\n\n"
        "- [ ] Dach prüfen\n- Der Zustand „Klassifiziert“ gilt weiter.\n\n## Ende\nLetzter Absatz.\n")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class CommentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = make_vault(Path(self.tmp.name) / "Tresor", {"wiki/Haus.md": NOTE, "Andere.md": "# Andere\n"})
        self.cdir = "Kommentare"

    def add(self, quote="", line=None, text="Bitte prüfen.", expected=None, note=NOTE, line_end=None):
        if expected is None:
            expected = comments.load(self.root, self.cdir, "wiki/Haus.md")[1]
        return comments.add(self.root, self.cdir, "wiki/Haus.md", note, quote, line, line_end, text, NOW, expected)

    def test_add_writes_only_comment_file(self):
        before = {p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()}
        r = self.add("drei Zimmer", 6, "Sind es nicht vier?")
        after = {p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(after - before, {"Kommentare/wiki/Haus.md"})
        text = (self.root / "Kommentare/wiki/Haus.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\ntyp: kommentare\nnotiz: wiki/Haus.md\n---\n"))
        self.assertIn("## 2030-01-02 09:05 · offen · " + r["comment"]["id"], text)
        self.assertIn("Stelle: Zeile 6\n> drei Zimmer\n<!-- umfeld: ", text)
        self.assertTrue(text.endswith("\nSind es nicht vier?\n"))
        c = r["comment"]
        self.assertEqual((c["line_from"], c["line_to"], c["detached"], c["whole"]), (6, 6, False, False))
        self.assertTrue(c["before"].endswith("Das Haus hat **"))
        self.assertTrue(c["after"].startswith("und einen"))

    def test_note_bytes_unchanged(self):
        p = self.root / "wiki/Haus.md"
        h, st = sha(p), p.stat().st_mtime_ns
        r = self.add("Dach prüfen", 9)
        kid = r["comment"]["id"]
        fp = comments.update_text(self.root, self.cdir, "wiki/Haus.md", kid, "Neuer Text", r["fp"])
        fp = comments.set_status(self.root, self.cdir, "wiki/Haus.md", kid, "erledigt", NOW, fp)
        comments.set_status(self.root, self.cdir, "wiki/Haus.md", kid, "offen", NOW, fp)
        self.assertEqual((sha(p), p.stat().st_mtime_ns), (h, st))

    def test_file_format_roundtrip_keeps_manual_text(self):
        manual = ("---\ntyp: kommentare\nnotiz: wiki/Haus.md\nnoch: etwas\n---\nVorwort von Hand.\n\n"
                  "## 2030-01-01 08:00 · offen · k-0001\nStelle: ganze Notiz\n\n  Eingerückt *von Hand*  \n\n"
                  "### Unterpunkt von Hand\nmehr\n\n"
                  "## 2030-01-01 08:30 · erledigt 2030-01-01 · k-0002\nStelle: Zeile 6–7\n> drei\n\nAlt.\n")
        make_vault(self.root, {"Kommentare/wiki/Haus.md": manual})
        f = comments.parse_file(manual)
        self.assertEqual(comments.render_file(f), manual)
        self.assertEqual([c.id for c in f.comments], ["k-0001", "k-0002"])
        self.assertEqual(f.comments[1].status_date, "2030-01-01")
        self.assertIn("### Unterpunkt von Hand", f.comments[0].text)
        fp = comments.load(self.root, self.cdir, "wiki/Haus.md")[1]
        fp = comments.set_status(self.root, self.cdir, "wiki/Haus.md", "k-0001", "verworfen", NOW, fp)
        self.add("Letzter Absatz", 13, "Neu dazu.", expected=fp)
        text = (self.root / "Kommentare/wiki/Haus.md").read_text(encoding="utf-8")
        self.assertIn("Vorwort von Hand.", text)
        self.assertIn("noch: etwas", text)
        self.assertIn("## 2030-01-01 08:00 · verworfen 2030-01-02 · k-0001\nStelle: ganze Notiz\n\n"
                      "  Eingerückt *von Hand*  \n\n### Unterpunkt von Hand\nmehr\n", text)
        self.assertIn("Stelle: Zeile 6–7\n> drei\n\nAlt.\n", text)
        self.assertEqual(len(comments.parse_file(text).comments), 3)

    def test_status_never_deletes(self):
        r = self.add("drei Zimmer", 6)
        kid = r["comment"]["id"]
        fp = r["fp"]
        for st in ("erledigt", "verworfen", "offen", "erledigt"):
            fp = comments.set_status(self.root, self.cdir, "wiki/Haus.md", kid, st, NOW, fp)
            listed = comments.list_for(self.root, self.cdir, "wiki/Haus.md", NOTE)["comments"]
            self.assertEqual([(c["id"], c["status"]) for c in listed], [(kid, st)])
        with self.assertRaises(comments.CommentError):
            comments.set_status(self.root, self.cdir, "wiki/Haus.md", kid, "gelöscht", NOW, fp)
        self.assertNotIn("delete", dir(comments))

    def test_anchor_after_lines_inserted_above(self):
        r = self.add("Letzter Absatz", 12)
        self.assertEqual(r["comment"]["line_from"], 12)
        changed = NOTE.replace("# Haus\n", "# Haus\nNeu eins\nNeu zwei\n\n")
        c = comments.list_for(self.root, self.cdir, "wiki/Haus.md", changed)["comments"][0]
        self.assertEqual((c["line_from"], c["line_to"], c["detached"]), (15, 15, False))
        self.assertEqual(c["stored_from"], 12)

    def test_anchor_nearest_of_multiple(self):
        note = "# A\nwort eins\n\nfüll\nfüll\nwort eins\n\nfüll\nfüll\nfüll\nwort eins\n"
        r = comments.add(self.root, self.cdir, "wiki/Haus.md", note, "wort eins", 7, None, "x", NOW, "")
        self.assertEqual(r["comment"]["line_from"], 6)
        r = comments.add(self.root, self.cdir, "wiki/Haus.md", note, "wort eins", 10, None, "y", NOW, r["fp"])
        self.assertEqual(r["comment"]["line_from"], 11)
        c = comments.Comment(id="k-0000", created="", line_from=2, line_to=2, quote="wort eins")
        self.assertEqual(comments.anchor(note, c), (2, 2))

    def test_anchor_detached(self):
        r = self.add("Klassifiziert", 10)
        gone = NOTE.replace("Der Zustand „Klassifiziert“ gilt weiter.", "Der Zustand entfällt.")
        c = comments.list_for(self.root, self.cdir, "wiki/Haus.md", gone)["comments"][0]
        self.assertTrue(c["detached"])
        self.assertIsNone(c["line_from"])
        self.assertEqual(c["id"], r["comment"]["id"])
        whole = self.add("", None, "Ganze Notiz")["comment"]
        self.assertTrue(whole["whole"])
        self.assertFalse(whole["detached"])

    def test_anchor_ignores_markdown_marks(self):
        # Zitat aus der Anzeige: ohne **, [[ ]], Listenzeichen, Kästchen, Leerraum über Zeilen hinweg
        self.assertEqual(self.add("hat drei Zimmer und einen Garten", 6)["comment"]["line_from"], 6)
        self.assertEqual(self.add("Dach prüfen", 8)["comment"]["line_from"], 8)
        note = "# T\nSiehe [die Seite](https://beispiel.invalid/x_y) hier\n| a | b |\n|---|---|\n| eins | zwei |\n"
        r = comments.add(self.root, self.cdir, "Andere.md", note, "die Seite hier", 2, None, "x", NOW, "")
        self.assertEqual(r["comment"]["line_from"], 2)
        r = comments.add(self.root, self.cdir, "Andere.md", note, "eins\tzwei", 5, None, "y", NOW, r["fp"])
        self.assertEqual(r["comment"]["line_from"], 5)
        multi = self.add("Dach prüfen\nDer Zustand", 8)["comment"]
        self.assertEqual((multi["line_from"], multi["line_to"]), (8, 9))

    def test_quote_not_in_source_keeps_block_lines(self):
        c = self.add("gibt es so nicht", 6, line_end=7)["comment"]
        self.assertEqual((c["line_from"], c["line_to"], c["quote"], c["detached"]), (6, 7, "", False))

    def test_comment_ids_unique_fixed_clock(self):
        fp, ids = "", set()
        for _ in range(30):
            r = comments.add(self.root, self.cdir, "wiki/Haus.md", NOTE, "", None, None, "gleich", NOW, fp)
            fp = r["fp"]
            ids.add(r["comment"]["id"])
        self.assertEqual(len(ids), 30)
        listed = comments.list_for(self.root, self.cdir, "wiki/Haus.md", NOTE)
        self.assertEqual(len({c["id"] for c in listed["comments"]}), 30)
        self.assertEqual(listed["open"], 30)

    def test_conflict_when_file_changed(self):
        r = self.add("drei Zimmer", 6)
        with self.assertRaises(vaultwrite.WriteConflict):
            self.add("Dach prüfen", 9, expected="1-2-alt")
        with self.assertRaises(vaultwrite.WriteConflict):
            self.add("Dach prüfen", 9, expected="")  # Datei gibt es schon
        self.assertEqual(len(comments.list_for(self.root, self.cdir, "wiki/Haus.md", NOTE)["comments"]), 1)
        self.assertTrue(r["fp"])

    def test_text_with_heading_line_escaped(self):
        bad = "Erste Zeile\n## 2030-01-01 08:00 · offen · k-9999\nDanach"
        r = self.add("", None, bad)
        listed = comments.list_for(self.root, self.cdir, "wiki/Haus.md", NOTE)["comments"]
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], r["comment"]["id"])
        for t in ("", "   ", "x" * (comments.TEXT_MAX + 1)):
            with self.assertRaises(comments.CommentError):
                self.add("", None, t)

    def test_list_all_groups_and_missing_notes(self):
        self.add("drei Zimmer", 6, "a")
        r = comments.add(self.root, self.cdir, "Weg.md", "", "", None, None, "b", NOW, "")
        comments.set_status(self.root, self.cdir, "Weg.md", r["comment"]["id"], "erledigt", NOW, r["fp"])
        make_vault(self.root, {"Kommentare/fremd.md": "# Keine Kommentar-Datei\n"})
        texts = {"wiki/Haus.md": NOTE}
        res = comments.list_all(self.root, self.cdir, "offen", texts.get)
        self.assertEqual((res["open"], res["total"]), (1, 2))
        self.assertEqual([g["note"] for g in res["groups"]], ["wiki/Haus.md"])
        res = comments.list_all(self.root, self.cdir, "alle", texts.get)
        self.assertEqual([(g["note"], g["missing"]) for g in res["groups"]], [("Weg.md", True), ("wiki/Haus.md", False)])
        self.assertEqual(comments.list_all(self.root, "Fehlt", "alle", texts.get)["groups"], [])

    def test_reopen_both_kinds_of_closed(self):
        a = self.add("", None, "a")["comment"]["id"]
        b = self.add("", None, "b")["comment"]["id"]
        self.assertEqual(comments.dismiss_open(self.root, self.cdir, "wiki/Haus.md", NOW), [a, b])
        self.assertEqual(comments.reopen(self.root, self.cdir, "wiki/Haus.md", [a]), [a])
        self.assertEqual(comments.mark_done(self.root, self.cdir, "wiki/Haus.md", [a], NOW), [a])
        self.assertEqual(comments.reopen(self.root, self.cdir, "wiki/Haus.md", [a, "k-0000"]), [a])
        got = comments.list_for(self.root, self.cdir, "wiki/Haus.md", NOTE)["comments"]
        self.assertEqual([(c["id"], c["status"]) for c in got], [(a, "offen"), (b, "verworfen")])

    def test_move_with_a_renamed_page(self):
        kid = self.add("drei Zimmer", 6, "a")["comment"]["id"]
        self.assertTrue(comments.move(self.root, self.cdir, "wiki/Haus.md", "wiki/archiv/Haus.md"))
        self.assertFalse((self.root / "Kommentare/wiki/Haus.md").exists())
        text = (self.root / "Kommentare/wiki/archiv/Haus.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\ntyp: kommentare\nnotiz: wiki/archiv/Haus.md\n---\n"))
        got = comments.list_for(self.root, self.cdir, "wiki/archiv/Haus.md", NOTE)["comments"]
        self.assertEqual([(c["id"], c["line_from"]) for c in got], [(kid, 6)])
        self.assertFalse(comments.move(self.root, self.cdir, "Andere.md", "Neu.md"), "ohne Korrekturen passiert nichts")

    def test_interrupted_move_is_finished(self):
        """Die Datei liegt schon am neuen Platz, im Kopf steht noch die alte Seite."""
        self.add("drei Zimmer", 6, "a")
        make_vault(self.root, {"Kommentare/Neu.md": (self.root / "Kommentare/wiki/Haus.md").read_text(encoding="utf-8")})
        os.unlink(self.root / "Kommentare/wiki/Haus.md")
        self.assertTrue(comments.move(self.root, self.cdir, "wiki/Haus.md", "Neu.md"))
        self.assertIn("\nnotiz: Neu.md\n", (self.root / "Kommentare/Neu.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
