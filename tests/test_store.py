import sqlite3
import tempfile
import unittest
from pathlib import Path

from thebrain.note import parse_note
from thebrain.store import SCHEMA, build_store, schema_version, search


def fts5_available():
    c = sqlite3.connect(":memory:")
    try:
        c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        return True
    except sqlite3.Error:
        return False
    finally:
        c.close()


def N(path, text):
    return parse_note(path, text.encode("utf-8"), ["titel"], ["tags"])


@unittest.skipUnless(fts5_available(), "SQLite ohne FTS5: Suchdatenbank kann nicht getestet werden")
class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "index.sqlite"

    def build(self, notes):
        build_store(self.db, notes, {n.id: "" for n in notes})

    def test_search_finds_by_title_ranked_first(self):
        self.build([N("a.md", "---\ntitel: Anderes\n---\nGarten Garten Garten Text"),
                    N("b.md", "---\ntitel: Garten\n---\nirgendwas")])
        res = search(self.db, "Garten")
        self.assertEqual([r["id"] for r in res], ["b", "a"])
        self.assertEqual(res[1], {"id": "a", "title": "Anderes", "body": "Garten Garten Garten Text", "stage": 0, "marks": ["garten"]})

    def test_search_umlaut_and_prefix(self):
        self.build([N("a.md", "# Große Idee\ntext"), N("b.md", "# Über Fahrräder\nx")])
        self.assertEqual([r["id"] for r in search(self.db, "Große")], ["a"])
        self.assertEqual([r["id"] for r in search(self.db, "grosse")], ["a"])
        self.assertEqual([r["id"] for r in search(self.db, "über")], ["b"])
        self.assertEqual([r["id"] for r in search(self.db, "uber")], ["b"])
        self.assertEqual([r["id"] for r in search(self.db, "gro")], ["a"])

    def test_search_special_chars_no_error(self):
        self.build([N("a.md", "# A\ntext")])
        for q in ['"(*', "", "   ", "AND OR NOT", "a-b", "'; DROP TABLE notes;--"]:
            self.assertIsInstance(search(self.db, q), list)
        self.assertEqual(search(self.db, '"(*'), [])

    def test_rebuild_replaces_old(self):
        self.build([N("a.md", "# Alt\nfoo")])
        self.build([N("b.md", "# Neu\nbar")])
        self.assertEqual(search(self.db, "foo"), [])
        self.assertEqual(len(search(self.db, "bar")), 1)
        self.assertFalse(self.db.with_suffix(".tmp").exists())

    def test_tags_with_spaces_stay_whole(self):
        self.build([N("a.md", "---\ntags: [haus technik, Garten]\n---\n# A\n")])
        from thebrain.store import note_meta
        self.assertEqual(note_meta(self.db, "a")["tags"], ["Garten", "haus technik"])
        self.assertEqual([h["id"] for h in search(self.db, "technik")], ["a"])

    def test_limit(self):
        self.build([N(f"n{i}.md", "# T\ngemeinsam") for i in range(5)])
        self.assertEqual(len(search(self.db, "gemeinsam", limit=3)), 3)


@unittest.skipUnless(fts5_available(), "SQLite ohne FTS5")
class StoreV2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "index.sqlite"

    def test_backlinks_sorted(self):
        from thebrain.store import backlinks, list_notes, note_meta
        notes = [N("z.md", "# zebra\n[[ziel]]"), N("a/b.md", "# Apfel\n[[ziel]]"), N("ziel.md", "#t\n# Ziel")]
        build_store(self.db, notes, {"z": "", "a/b": "a", "ziel": ""},
                    edges=[("z", "ziel"), ("a/b", "ziel")], assets=["bild.png"])
        self.assertEqual(backlinks(self.db, "ziel"), [{"id": "a/b", "title": "Apfel"}, {"id": "z", "title": "zebra"}])
        self.assertEqual(backlinks(self.db, "z"), [])
        self.assertEqual(note_meta(self.db, "a/b"),
                         {"id": "a/b", "path": "a/b.md", "title": "Apfel", "cluster": "a", "tags": []})
        self.assertEqual(note_meta(self.db, "ziel")["tags"], ["t"])
        self.assertIsNone(note_meta(self.db, "nix"))
        self.assertEqual([n["id"] for n in list_notes(self.db)], ["a/b", "z", "ziel"])

    def test_load_link_index(self):
        from thebrain.store import load_link_index
        build_store(self.db, [N("a/n.md", "x")], {"a/n": ""}, assets=["a/bild.png"])
        li = load_link_index(self.db)
        self.assertEqual(li.resolve_note("x", "n"), ("a/n", ["a/n"]))
        self.assertEqual(li.resolve_asset("x", "bild.png"), "a/bild.png")

    def test_old_schema_returns_empty(self):
        from thebrain.store import backlinks, list_notes, load_link_index, note_meta, schema_version
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE notes(id TEXT PRIMARY KEY, title TEXT, cluster TEXT, tags TEXT, size INTEGER, words INTEGER)")
        con.execute("INSERT INTO notes VALUES ('a','A','','',1,1)")
        con.commit()
        con.close()
        self.assertEqual(schema_version(self.db), 0)
        self.assertEqual(backlinks(self.db, "a"), [])
        self.assertIsNone(note_meta(self.db, "a"))
        self.assertEqual(list_notes(self.db), [])
        self.assertEqual(load_link_index(self.db).resolve_note("x", "a"), (None, []))
        missing = Path(self.tmp.name) / "fehlt.sqlite"
        self.assertEqual(schema_version(missing), 0)
        self.assertEqual(list_notes(missing), [])
        self.assertFalse(missing.exists())


@unittest.skipUnless(fts5_available(), "SQLite ohne FTS5")
class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "index.sqlite"

    def test_older_file_must_be_built_again(self):
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        con.execute("INSERT INTO meta VALUES ('schema', '4')")
        con.commit()
        con.close()
        self.assertEqual(schema_version(self.db), 0)  # 0 = neu einlesen nötig
        n = N("a.md", "---\nstatus: aktiv\n---\n# A\nText\n")
        n.mtime = 1234.5
        build_store(self.db, [n], {"a": ""})
        self.assertEqual(schema_version(self.db), SCHEMA)
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("SELECT mtime, chars FROM notes").fetchone(), (1234.5, 8))
        self.assertIn(("status", "aktiv"), con.execute("SELECT key, value FROM props").fetchall())
        self.assertEqual(con.execute("SELECT level, heading FROM sections").fetchall(), [(1, "A")])
        con.close()


if __name__ == "__main__":
    unittest.main()
