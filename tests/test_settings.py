"""Einstellungen für die ganze App (settings.json)."""
import json
import tempfile
import unittest
from pathlib import Path

from thebrain import settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"

    def test_defaults(self):
        self.assertEqual(settings.load(self.home), {"ki": "claude", "ki_ask": "", "claude_path": "", "claude_found": "", "run_minutes": 30, "notify": True,
                                                    "model_ask": "sonnet", "model_care": "", "gpt_ask": "", "gpt_care": ""})

    def test_changes_are_checked(self):
        s = settings.save(self.home, {"claude_path": " /opt/claude ", "run_minutes": 60, "notify": False,
                                      "model_ask": "haiku", "model_care": "opus"})
        self.assertEqual((s["claude_path"], s["run_minutes"], s["notify"]), ("/opt/claude", 60, False))
        self.assertEqual(settings.load(self.home), s)
        for bad in ({"claude_path": "claude"}, {"claude_path": 3}, {"run_minutes": 4}, {"run_minutes": 121},
                    {"run_minutes": True}, {"notify": 1}, {"model_ask": "gpt"}, {"model_care": None}, {"neu": 1},
                    {"claude_found": "/x"}, {"ki": "gemini"}, {"ki": ""}, {"ki_ask": "beide"}, {"ki": None}, {"gpt_ask": "sonnet"}, {"gpt_care": "gpt-9"}, "x"):
            with self.assertRaises(ValueError, msg=bad):
                settings.save(self.home, bad)
        self.assertEqual(settings.load(self.home), s)
        self.assertEqual(settings.save(self.home, {"claude_path": ""})["claude_path"], "")  # wieder automatisch suchen

    def test_found_path_only_from_the_core(self):
        self.assertEqual(settings.remember_found(self.home, "/opt/claude")["claude_found"], "/opt/claude")
        self.assertEqual(settings.remember_found(self.home, "relativ")["claude_found"], "")

    def test_broken_file_and_older_entries(self):
        self.home.mkdir()
        f = self.home / "settings.json"
        f.write_text("kaputt", encoding="utf-8")
        self.assertEqual(settings.load(self.home)["run_minutes"], 30)
        f.write_text(json.dumps({"run_minutes": 900, "notify": False, "handoff_mode": "terminal"}), encoding="utf-8")
        s = settings.save(self.home, {"model_ask": "opus"})
        self.assertEqual((s["run_minutes"], s["notify"]), (30, False))
        self.assertNotIn("handoff_mode", s)
        self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["handoff_mode"], "terminal")  # für 0.10.1


if __name__ == "__main__":
    unittest.main()
