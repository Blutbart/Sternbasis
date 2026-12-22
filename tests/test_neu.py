import tempfile
import unittest
from datetime import date
from pathlib import Path

from tests.helpers import Clock, make_vault
from thebrain import backup, config, neu, rules, vorschlag

TODAY = date(2030, 1, 6)


class NewBrainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(vorschlag.forget_all)
        self.base = Path(self.tmp.name).resolve()
        self.home = self.base / "app"
        self.clock = Clock()

    def vault(self, files, name="Wissen"):
        root = make_vault(self.base / name, files)
        root.mkdir(exist_ok=True)
        return root, config.add_vault(self.home, root)

    def preview(self, brains=(), **kw):
        return neu.preview(self.home, kw, list(brains), TODAY, self.clock)

    def create(self, pid):
        return neu.create(self.home, pid, self.clock)

    def test_inside_an_included_folder(self):
        root, v = self.vault({"CLAUDE.md": "# Mein Ordner\n\nKurz antworten.\n"})
        p = self.preview(vault=v.id, folder="", name="Zuhause", purpose="Haus und Garten.", kind="privat",
                         areas=["Haus", "Küche & Bad"])
        paths = {f["path"]: f["new"] for f in p["files"]}
        self.assertEqual(paths, {"Zuhause/AGENTS.md": True, "Zuhause/CLAUDE.md": True, "Zuhause/wiki/start.md": True,
                                 "Zuhause/wiki/index.md": True, "Zuhause/wiki/log.md": True,
                                 "Zuhause/wiki/meine-arbeitsregeln.md": True, "CLAUDE.md": False})
        self.assertFalse((root / "Zuhause").exists())  # die Vorschau schreibt nichts
        r = self.create(p["id"])
        self.assertEqual((r["vault"], r["rel"], r["folder"]), (v.id, "Zuhause", str(root / "Zuhause")))
        self.assertEqual(sorted(x.name for x in (root / "Zuhause").iterdir()), ["AGENTS.md", "CLAUDE.md", "raw", "wiki"])
        self.assertEqual(sorted(x.name for x in (root / "Zuhause/wiki").iterdir()),
                         ["index.md", "log.md", "meine-arbeitsregeln.md", "start.md"])
        agents = (root / "Zuhause/AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("  - `kueche-bad/`: Küche & Bad\n", agents)
        self.assertIn("nur Privates", agents)
        self.assertEqual((root / "Zuhause/CLAUDE.md").read_text(encoding="utf-8"), "@AGENTS.md\n")
        self.assertIn("## [2030-01-06] regel | Zuhause angelegt", (root / "Zuhause/wiki/log.md").read_text(encoding="utf-8"))
        main = (root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("Kurz antworten.", main)
        self.assertIn("`Zuhause/AGENTS.md`", main)
        self.assertEqual(len(backup.list_backups(self.home, v.id)), 1)
        found = rules.check(root, "Zuhause", [{"rel": "Zuhause", "name": "Zuhause", "purpose": ""}])
        self.assertEqual([c["id"] for c in found["checks"] if not c["ok"]], [])

    def test_signpost_names_the_other_brains_too(self):
        root, v = self.vault({"Alt/AGENTS.md": "# Alt: Regeln für Claude\n", "Alt/wiki/start.md": "# Start\n"})
        p = self.preview([{"rel": "Alt", "name": "Alt", "purpose": "Früheres"}], vault=v.id, folder="", name="Neu")
        self.create(p["id"])
        main = (root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("**Alt** (Früheres): Regeln in `Alt/AGENTS.md`", main)
        self.assertIn("**Neu**: Regeln in `Neu/AGENTS.md`", main)

    def test_own_place_becomes_its_own_folder_in_the_app(self):
        parent = make_vault(self.base / "Dokumente", {"brief.txt": "x"})
        p = self.preview(path=str(parent), name="Mein Wissen", purpose="Alles Private")
        self.assertIn("Mein Wissen/AGENTS.md", [f["path"] for f in p["files"]])
        self.assertIn(str(parent / "Mein Wissen"), p["outside"])
        r = self.create(p["id"])
        v = config.get_vault(self.home, r["vault"])
        self.assertEqual((v.path, v.name, r["rel"]), (str(parent / "Mein Wissen"), "Mein Wissen", ""))
        self.assertIsNone(v.catalog_path)
        self.assertTrue((parent / "Mein Wissen/raw").is_dir())
        self.assertFalse((parent / "CLAUDE.md").exists())  # außerhalb des Brains wird nichts geschrieben

    def test_existing_folder_is_completed_never_overwritten(self):
        root = make_vault(self.base / "Vorhanden", {"wiki/start.md": "Meins", "notiz.md": "# Notiz\n"})
        p = self.preview(path=str(root), name="")
        self.assertTrue(p["exists"])
        self.assertNotIn("wiki/start.md", [f["path"] for f in p["files"]])
        r = self.create(p["id"])
        self.assertEqual((root / "wiki/start.md").read_text(encoding="utf-8"), "Meins")
        self.assertEqual((config.get_vault(self.home, r["vault"]).name, r["rel"]), ("Vorhanden", ""))
        again = self.preview(path=str(root), name="")
        self.assertEqual((again["files"], again["id"]), ([], None))

    def test_folder_with_own_rules_keeps_them(self):
        root, v = self.vault({"Haus/CLAUDE.md": "# Haus\n\n1. Meine Regel.\n"})
        p = self.preview(vault=v.id, folder="", name="Haus")
        paths = [f["path"] for f in p["files"]]
        self.assertNotIn("Haus/AGENTS.md", paths)
        self.assertNotIn("Haus/CLAUDE.md", paths)
        self.assertIn("Haus/wiki/start.md", paths)

    def test_path_inside_an_included_folder_counts_as_there(self):
        root, v = self.vault({"Unter/x.md": "x"})
        p = self.preview(path=str(root / "Unter"), name="Neu")
        r = self.create(p["id"])
        self.assertEqual((r["vault"], r["rel"]), (v.id, "Unter/Neu"))
        self.assertEqual(len(config.load_registry(self.home)), 1)

    def test_bad_input(self):
        root, v = self.vault({"datei.md": "x"})
        for kw in ({"vault": v.id, "folder": "", "name": ""}, {"vault": v.id, "folder": "", "name": "a/b"},
                   {"vault": v.id, "folder": "../weg", "name": "a"}, {"vault": v.id, "folder": "fehlt", "name": "a"},
                   {"vault": v.id, "folder": "", "name": ".versteckt"}, {"vault": v.id, "folder": "", "name": "datei.md"},
                   {"path": str(self.base / "fehlt"), "name": "a"}, {"path": "relativ", "name": "a"},
                   {"path": str(self.base), "name": ""},  # enthält schon einen eingebundenen Ordner
                   {"vault": v.id, "folder": "", "name": "a", "kind": "geheim"},
                   {"vault": v.id, "folder": "", "name": "a", "areas": ["…"]},
                   {"vault": v.id, "folder": "", "name": "a", "areas": [f"b{i}" for i in range(20)]},
                   {"name": "a"}):
            with self.assertRaises(ValueError, msg=str(kw)):
                self.preview(**kw)
        self.assertEqual(sorted(x.name for x in root.iterdir()), ["datei.md"])

    def test_expired_preview(self):
        root, v = self.vault({})
        p = self.preview(vault=v.id, folder="", name="A")
        self.clock.forward(minutes=31)
        with self.assertRaises(vorschlag.ProposalGone):
            self.create(p["id"])
        self.assertFalse((root / "A").exists())


if __name__ == "__main__":
    unittest.main()
