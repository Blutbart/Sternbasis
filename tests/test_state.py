"""Merkzettel der Oberfläche (ui-state.json): Darstellung, zuletzt gelesen, gemerkt, vorgemerkt."""
import json
import tempfile
import unittest
from pathlib import Path

from thebrain import config, state


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        root = Path(self.tmp.name) / "T"
        root.mkdir()
        self.vid = config.add_vault(self.home, root).id
        self.file = self.home / "ui-state.json"

    def raw(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    def test_defaults(self):
        s = state.load(self.home)
        self.assertEqual(s["appearance"], {"theme": "system", "reading": "medium", "motion": True, "names": True, "sound": False, "voice": False,
                                           "scenes": True, "glass": 0})
        self.assertEqual((s["active_vault"], s["active_brain"], s["view"]), ("", "", "station"))
        self.assertEqual((s["recent"], s["favorites"], s["trash_marks"], s["care_hidden"]), ({}, {}, {}, {}))

    def test_a_change_leaves_the_rest_alone(self):
        state.save(self.home, {"favorites": {self.vid: ["a.md"]}, "appearance": {"theme": "dark"}, "view": "liste"})
        s = state.save(self.home, {"appearance": {"glass": 40}})
        self.assertEqual((s["appearance"]["theme"], s["appearance"]["glass"]), ("dark", 40))
        self.assertEqual((s["favorites"], s["view"]), ({self.vid: ["a.md"]}, "liste"))
        self.assertEqual(state.load(self.home), s)

    def test_every_view_can_be_kept(self):
        for view in ("gehirn", "liste", "station"):
            self.assertEqual((state.save(self.home, {"view": view})["view"], state.load(self.home)["view"]), (view, view))

    def test_bad_values_become_the_default(self):
        s = state.save(self.home, {"appearance": {"theme": "bunt", "reading": 3, "motion": "nein", "names": 0,
                                                  "glass": 400}, "view": "ring", "favorites": "kaputt",
                                   "active_brain": 7})
        self.assertEqual(s["appearance"], state.load(Path(self.tmp.name) / "leer")["appearance"])
        self.assertEqual((s["view"], s["favorites"], s["active_brain"]), ("station", {}, ""))
        self.file.write_text("kaputt", encoding="utf-8")
        self.assertEqual(state.load(self.home)["view"], "station")

    def test_lists_are_clean_and_limited(self):
        ids = [f"n{i}.md" for i in range(900)]
        s = state.save(self.home, {"trash_marks": {self.vid: ["a.md", "a.md", 3, "b.md", ""], "weg": ["x.md"], 5: ["y"]},
                                   "favorites": {self.vid: ids}, "recent": {self.vid: ids}})
        self.assertEqual(s["trash_marks"], {self.vid: ["a.md", "b.md"]})  # unbekannte Ordner fallen weg
        self.assertEqual((len(s["favorites"][self.vid]), len(s["recent"][self.vid])), (500, 20))
        self.assertEqual(state.save(self.home, {"trash_marks": {self.vid: []}})["trash_marks"], {})

    def test_unmark_after_deleting(self):
        state.save(self.home, {"trash_marks": {self.vid: ["a.md", "b.md", "c.md"]}, "favorites": {self.vid: ["a.md"]}})
        s = state.unmark_trash(self.home, self.vid, ["a.md", "c.md", "x.md"])
        self.assertEqual((s["trash_marks"], s["favorites"]), ({self.vid: ["b.md"]}, {self.vid: ["a.md"]}))

    def test_entries_of_older_versions_stay_in_the_file(self):
        self.file.write_text(json.dumps({"overview_mode": "cloud", "profile": {"name": "A"},
                                         "appearance": {"theme": "light", "figure": "ship"}}), encoding="utf-8")
        s = state.save(self.home, {"appearance": {"motion": False}})
        self.assertNotIn("profile", s)
        self.assertNotIn("figure", s["appearance"])
        raw = self.raw()
        self.assertEqual((raw["profile"], raw["overview_mode"], raw["appearance"]["figure"]), ({"name": "A"}, "cloud", "ship"))
        self.assertEqual((raw["appearance"]["theme"], raw["appearance"]["motion"]), ("light", False))


if __name__ == "__main__":
    unittest.main()
