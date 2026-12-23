import os
import tempfile
import unittest
from pathlib import Path

from thebrain.catalog import FORMER, MARKER, CatalogConflict, render_catalog, write_catalog


def graph():
    nodes = [
        {"id": "a/n1", "title": "Eins", "cluster": "a", "in": 1},
        {"id": "a/n2", "title": "Zwei", "cluster": "a", "in": 3},
        {"id": "a/n3", "title": "Drei", "cluster": "a", "in": 3},
        {"id": "r", "title": "Wurzel", "cluster": "", "in": 0},
    ]
    return {
        "vault": {"id": "t", "name": "Tresor"},
        "stats": {"notes": 4, "edges": 7, "broken": 2, "ambiguous": 0, "clusters": 2},
        "clusters": [{"id": "", "label": "Tresor", "count": 1}, {"id": "a", "label": "a", "count": 3}],
        "nodes": nodes,
    }


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_render_has_marker_first_line(self):
        self.assertEqual(render_catalog(graph(), 10).splitlines()[0], MARKER)

    def test_render_top_n_and_order(self):
        out = render_catalog(graph(), 2)
        self.assertIn("# Katalog: Tresor", out)
        self.assertLess(out.index("## Tresor"), out.index("## a"))
        self.assertIn("- [[a/n2|Zwei]] – 3 Verweise", out)
        self.assertIn("- [[a/n3|Drei]] – 3 Verweise", out)
        self.assertLess(out.index("a/n2"), out.index("a/n3"))
        self.assertNotIn("a/n1", out)
        self.assertIn("`a` · 3 Seiten", out)
        self.assertTrue(out.endswith("\n"))

    def test_write_new_then_unchanged(self):
        c = render_catalog(graph(), 10)
        self.assertEqual(write_catalog(self.root, "INDEX.md", c), "geschrieben")
        p = self.root / "INDEX.md"
        os.utime(p, (1000, 1000))
        self.assertEqual(write_catalog(self.root, "INDEX.md", c), "unveraendert")
        self.assertEqual(p.stat().st_mtime, 1000)
        self.assertEqual(os.listdir(self.root), ["INDEX.md"])

    def test_takes_over_the_catalog_of_the_former_app(self):
        (self.root / "INDEX.md").write_text(FORMER + " Nicht von Hand bearbeiten. -->\nalt\n", encoding="utf-8")
        self.assertEqual(write_catalog(self.root, "INDEX.md", MARKER + "\nneu\n"), "geschrieben")

    def test_overwrites_own_older_catalog(self):
        write_catalog(self.root, "INDEX.md", MARKER + "\nalt\n")
        self.assertEqual(write_catalog(self.root, "INDEX.md", MARKER + "\nneu\n"), "geschrieben")
        self.assertIn("neu", (self.root / "INDEX.md").read_text(encoding="utf-8"))

    def test_refuses_foreign_file(self):
        p = self.root / "INDEX.md"
        p.write_text("# Mein Index\n", encoding="utf-8")
        with self.assertRaises(CatalogConflict) as cm:
            write_catalog(self.root, "INDEX.md", render_catalog(graph(), 10))
        self.assertIn("INDEX.md", str(cm.exception))
        self.assertEqual(p.read_text(encoding="utf-8"), "# Mein Index\n")
        self.assertEqual(os.listdir(self.root), ["INDEX.md"])


if __name__ == "__main__":
    unittest.main()
