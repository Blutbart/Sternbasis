"""Fundliste ohne KI. „Heute“ kommt immer als Parameter, nie von der echten Uhr."""
import tempfile
import unicodedata
import unittest
from datetime import date
from pathlib import Path

from tests.helpers import Drive, make_vault
from tests.test_store import fts5_available
from thebrain import care
from thebrain.config import add_vault, get_vault, update_vault, vault_data_dir
from thebrain.graph import resolve_links
from thebrain.indexer import run_index
from thebrain.note import parse_note
from thebrain.scan import rule_matcher
from thebrain.store import build_store, list_notes

TODAY = date(2030, 1, 6)
LONG = "Ein ganzer Satz mit genug Text für eine richtige Seite. " * 12


def N(path, text):
    return parse_note(path, text.encode("utf-8"), ["titel"], ["tags"])


class RuleMatcherTests(unittest.TestCase):
    def test_same_rules_as_exclude(self):
        m = rule_matcher(["/raw/", "archiv/", "*.tmp.md"])
        self.assertTrue(m("raw/a.md"))
        self.assertTrue(m("raw/x/y.md"))
        self.assertFalse(m("wiki/raw/a.md"))       # /raw/ nur ab der Wurzel
        self.assertTrue(m("a/archiv/b.md"))        # archiv/ überall
        self.assertTrue(m("x/notiz.tmp.md"))
        self.assertFalse(m("x/notiz.md"))
        self.assertFalse(rule_matcher([])("raw/a.md"))
        self.assertTrue(rule_matcher(["/Mein Brain/raw/"])("Mein Brain/raw/a.md"))

    def test_every_form_works(self):
        """Ein Eintrag, der still nichts bewirkt, wäre das Schlimmste: Der Mensch hält den Ordner dann für gesperrt."""
        for rule, yes, no in (
                ("Haus/Privat/", ("Haus/Privat/a.md", "Haus/Privat/", "Garten/Haus/Privat/tief/a.md"), ("Haus/a.md", "Privat/a.md", "Haus/Privat")),
                ("raw/privat/", ("Haus/raw/privat/a.md", "raw/privat/a.md"), ("Haus/raw/a.md",)),       # so gemeint: in jedem Brain
                ("/Haus/wiki/geheim.md", ("Haus/wiki/geheim.md",), ("Haus/wiki/offen.md", "Garten/Haus/wiki/geheim.md")),
                ("Privat", ("Privat/a.md", "Haus/wiki/Privat/tief/a.md", "Haus/Privat"), ("Haus/Privatpost.md", "privat.md")),
                ("Privat/**", ("Privat/a.md", "Haus/Privat/tief/a.md"), ("Haus/a.md",)),
                ("**/Privat/", ("Privat/a.md", "Haus/Privat/a.md"), ("Haus/a.md",)),
                ("Haus/**/Alt/", ("Haus/Alt/a.md", "Haus/wiki/tief/Alt/a.md"), ("Garten/Alt/a.md",)),
                ("raw/*.pdf", ("Haus/raw/scan.pdf", "raw/scan.pdf"), ("Haus/raw/tief/scan.pdf", "Haus/raw/a.md")),
                ("Priv*/", ("Haus/Privat/a.md",), ("Haus/Privatpost.md",)),
                ("Notizen [alt]/", ("Notizen [alt]/a.md",), ("Notizen/a.md",)),
                ("./Privat/", ("Haus/Privat/a.md",), ("a.md",)),
                ("/", (), ("a.md", "Haus/a.md"))):
            m = rule_matcher([rule])
            for rel in yes:
                self.assertTrue(m(rel), (rule, rel))
            for rel in no:
                self.assertFalse(m(rel), (rule, rel))


class SourceHelperTests(unittest.TestCase):
    def test_entries_and_path_like(self):
        self.assertEqual(care.source_entries(["raw/a.md", " 'b/' ", ""]), ["raw/a.md", "b/"])
        self.assertEqual(care.source_entries("raw/a.md, raw/b.md"), ["raw/a.md", "raw/b.md"])
        for e in ["raw/gespraeche/", "raw/a.md", "bild.png", "raw/Mein Chat.md", "/oben/x.pdf"]:
            self.assertTrue(care.is_path_like(e), e)
        for e in ["archiv#1114", "https://example.org/a.md", "Angabe im Gespräch, 2029-11-23", "[[Seite]]", "A/B sagt",
                  "", "mailto:x"]:
            self.assertFalse(care.is_path_like(e), e)

    def test_resolve_upwards_and_inside(self):
        with tempfile.TemporaryDirectory() as t:
            root = make_vault(Path(t) / "v", {"brain/raw/a.md": "x", "brain/wiki/s.md": "y", "oben.md": "z"})
            self.assertEqual(care.resolve_source(root, "brain/wiki/s.md", "raw/a.md"), "brain/raw/a.md")
            self.assertEqual(care.resolve_source(root, "brain/wiki/s.md", "raw/"), "brain/raw")
            self.assertEqual(care.resolve_source(root, "brain/wiki/s.md", "/oben.md"), "oben.md")
            self.assertIsNone(care.resolve_source(root, "brain/wiki/s.md", "raw/fehlt.md"))
            (Path(t) / "draussen.md").write_text("x")
            self.assertIsNone(care.resolve_source(root, "brain/wiki/s.md", "../../../draussen.md"))


@unittest.skipUnless(fts5_available(), "SQLite ohne FTS5")
class ListTests(unittest.TestCase):
    """Jede Liste für sich, mit einem kleinen Brain im Speicher."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "v"
        self.db = Path(self.tmp.name) / "index.sqlite"

    def found(self, write, rows=None, hidden=(), files=None):
        """files: {Pfad: Text}. Alle Seiten unter wiki/ gehören zur Prüfung, außer Archiv. Aufgeteilt wie in brains.py."""
        if write:
            make_vault(self.root, write)
        files = files or write
        notes = [N(p, t) for p, t in files.items()]
        res = resolve_links(notes)
        build_store(self.db, notes, {n.id: "" for n in notes}, edges=res.edges)
        graph = {"broken": res.broken, "ambiguous": res.ambiguous, "edges": res.edges}
        core = [n for n in notes if n.path.count("/") == 1 and n.path.startswith("wiki/")]
        sources = [n for n in notes if n.path.startswith("wiki/quellen/")]
        pages = [n for n in notes if n.path.startswith("wiki/") and n not in core and n not in sources and "/archiv/" not in n.path]
        row = lambda n: [n.id, n.title, "", 0, 0, (rows or {}).get(n.id, 21_900), 0]
        view = {"core": [row(n) for n in core], "pages": [row(n) for n in pages], "sources": [row(n) for n in sources]}
        return care.findings(self.db, graph, view, self.root, TODAY, hidden)

    def ids(self, found, kind):
        return [i["id"] for i in found.get(kind, {"items": []})["items"]]

    def test_same_title_ignores_case_and_unicode_form(self):
        f = self.found({"wiki/a/x.md": "# Über Größe\n" + LONG, "wiki/b/y.md": f"# {unicodedata.normalize('NFD', 'über größe')}\n" + LONG,
                        "wiki/b/z.md": "# Allein\n" + LONG, "wiki/archiv/alt.md": "# Über Größe\n" + LONG})
        self.assertEqual([n["id"] for n in f["duplicates"]["items"][0]["notes"]], ["wiki/a/x", "wiki/b/y"])

    def test_open_contradictions_but_not_solved_ones(self):
        f = self.found({"wiki/a/x.md": "# X\n## Offene Widersprüche\n- Preis 10 oder 12?\n### Widerspruch im Detail\n- innen\n",
                        "wiki/a/y.md": "# Y\n## Widersprüche\n_Keine._\n", "wiki/a/z.md": "# Z\nWidersprüche im Text zählen nicht. " + LONG})
        self.assertEqual([(i["id"], i["heading"], i["items"][0]) for i in f["conflicts"]["items"]],
                         [("wiki/a/x", "Offene Widersprüche", "Preis 10 oder 12?")])

    def test_links_into_nothing_and_pages_worth_writing(self):
        files = {f"wiki/a/v{i}.md": f"# V{i}\n[[Nico]] {LONG}" for i in range(3)}
        f = self.found({**files, "wiki/a/w.md": "# W\n[[nur hier]] " + LONG, "wiki/log.md": "# Log\n[[alter-name]]\n"})
        self.assertEqual([(i["id"], i["target"]) for i in f["broken"]["items"]], [("wiki/a/w", "nur hier")])
        self.assertEqual([(g["target"], g["count"]) for g in f["missing_pages"]["items"]], [("Nico", 3)])

    def test_pages_the_index_forgot(self):
        files = {"wiki/index.md": "# Index\n- [[x]]\n", "wiki/a/x.md": "# X\n" + LONG, "wiki/a/y.md": "# Y\n" + LONG}
        self.assertEqual(self.ids(self.found(files), "unlisted"), ["wiki/a/y"])
        self.assertNotIn("unlisted", self.found({**files, "wiki/index.md": "# Index\nohne Verweise\n"}))

    def test_empty_and_thin_pages(self):
        files = {f"wiki/a/v{i}.md": f"# V{i}\n[[duenn]] {LONG}" for i in range(5)}
        f = self.found({**files, "wiki/a/leer.md": "---\ntitel: Leer\n---\nkurz", "wiki/a/duenn.md": "# Dünn\nNur ein Satz über die Person.\n"})
        self.assertEqual(self.ids(f, "empty"), ["wiki/a/leer"])
        self.assertEqual([(i["id"], i["mentions"]) for i in f["thin"]["items"]], [("wiki/a/duenn", 5)])

    def test_source_pages_and_the_start_page_may_be_short(self):
        files = {f"wiki/a/v{i}.md": f"# V{i}\n[[handbuch]] und [[start]] {LONG}" for i in range(5)}
        f = self.found({**files, "wiki/quellen/handbuch.md": "# Handbuch\nDas Wichtigste in einem Satz.\n", "wiki/start.md": "# Start\nWorum es hier geht, in einem Satz.\n",
                        "wiki/quellen/leer.md": "# Leer\nkurz"})
        self.assertNotIn("thin", f)
        self.assertEqual(self.ids(f, "empty"), ["wiki/quellen/leer"])

    def test_sources_that_do_not_exist(self):
        f = self.found({"raw/da.md": "x", "wiki/a/x.md": "---\nquellen: [raw/da.md, raw/weg.md, archiv#12, https://x.org/a.md]\n---\n" + LONG})
        self.assertEqual([(i["id"], i["source"]) for i in f["sources"]["items"]], [("wiki/a/x", "raw/weg.md")])

    def test_known_sources_do_not_touch_the_drive(self):
        """Auf einem Netzlaufwerk kostet jede Nachfrage Zeit. Was beim letzten Einlesen da war, steht in der Datenbank."""
        page = "---\nquellen: [{}]\n---\n" + LONG
        files = {"raw/da.md": "x", "wiki/a/x.md": page.format("raw/da.md"), "wiki/a/y.md": page.format("/raw/da.md, archiv#12")}
        self.found(files)
        drive = Drive(self, self.root)
        self.found({}, files=files)
        self.assertEqual(drive.calls, [])

    def test_long_lists_of_sources_are_read_in_full(self):
        names = [f"raw/eine-ziemlich-lange-datei-{k}.md" for k in range(12)]
        f = self.found({**{n: "x" for n in names}, "wiki/a/x.md": f"---\nquellen: [{', '.join(names)}, raw/weg.md]\n---\n" + LONG})
        self.assertEqual([i["source"] for i in f["sources"]["items"]], ["raw/weg.md"])

    def test_names_that_exist_twice(self):
        f = self.found({"wiki/a/x.md": "# X eins\n" + LONG, "wiki/b/x.md": "# X zwei\n" + LONG, "wiki/c/y.md": "# Y\n[[x]] " + LONG})
        self.assertEqual([(i["id"], i["target"], i["chosen"]) for i in f["ambiguous"]["items"]], [("wiki/c/y", "x", "wiki/a/x")])

    def test_old_pages_by_the_day_they_were_updated(self):
        day = (TODAY - date(1970, 1, 1)).days
        rows = {"wiki/a/x": day - 366, "wiki/a/y": day - 365, "wiki/a/z": 0, "wiki/log": day - 900}
        f = self.found({f"wiki/{p}.md": f"# {p}\n" + LONG for p in ("a/x", "a/y", "a/z", "log")}, rows)
        self.assertEqual([(i["id"], i["date"]) for i in f["stale"]["items"]], [("wiki/a/x", "2029-01-05")])

    def test_hidden_findings_stay_out_and_are_counted(self):
        files = {f"wiki/a/{k}.md": f"# {k}\nkurz" for k in "abc"}
        key = self.found(files)["empty"]["items"][1]["hide"]
        f = self.found(files, hidden=[key, "broken|egal"])
        self.assertEqual(self.ids(f, "empty"), ["wiki/a/a", "wiki/a/c"])
        self.assertEqual((f["empty"]["count"], f["empty"]["hidden"]), (2, 1))

    def test_lists_are_limited_but_counts_are_not(self):
        f = self.found({f"wiki/a/n{i:03d}.md": f"# N{i}\nx" for i in range(care.LIST_MAX + 5)})
        self.assertEqual((f["empty"]["count"], len(f["empty"]["items"])), (care.LIST_MAX + 5, care.LIST_MAX))

    def test_text_for_claude(self):
        f = self.found({"wiki/a/w.md": "# W\n[[nur hier]] " + LONG, "wiki/a/leer.md": "# Leer\nkurz"})
        text = care.as_text(f)
        self.assertIn("Verweise ins Leere:\n- `wiki/a/w.md`: `[[nur hier]]`", text)
        self.assertIn("Fast leere Seiten:\n- `wiki/a/leer.md`", text)
        self.assertEqual(care.as_text({}), "")
        many = {"empty": {"count": 50, "items": [{"id": f"wiki/a/{i}", "title": "x"} for i in range(50)]}}
        self.assertIn("… und 35 weitere", care.as_text(many))


@unittest.skipUnless(fts5_available(), "SQLite ohne FTS5")
class CommentDirTests(unittest.TestCase):
    def test_folder_of_corrections_is_never_indexed(self):
        with tempfile.TemporaryDirectory() as t:
            home = Path(t) / "home"
            root = make_vault(Path(t) / "Ordner", {
                "Haus.md": "# Haus\nText", "Kommentare/Haus.md": "---\ntyp: kommentare\nnotiz: Haus.md\n---\n## Kommentar",
                "Notizen/Kommentare/x.md": "# Tiefer\nnur oben ausgeschlossen"})
            vault = add_vault(home, root)
            db = vault_data_dir(home, vault.id) / "index.sqlite"
            run_index(home, vault.id, today=TODAY)
            self.assertEqual([n["id"] for n in list_notes(db)], ["Haus", "Notizen/Kommentare/x"])
            update_vault(home, vault.id, {"comment_dir": "Rückmeldungen"})
            self.assertEqual(get_vault(home, vault.id).comment_dir, "Rückmeldungen")
            run_index(home, vault.id, today=TODAY)
            self.assertIn("Kommentare/Haus", [n["id"] for n in list_notes(db)])


if __name__ == "__main__":
    unittest.main()
