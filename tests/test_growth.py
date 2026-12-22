"""Merkt sich, wann eine Seite zum ersten Mal da war (für die Zeitreise). Alle Tage fest, nie die echte Uhr."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from thebrain import growth

D1, D2 = date(2026, 6, 14), date(2026, 6, 15)


class UpdateTests(unittest.TestCase):
    def test_baseline_then_new(self):
        with tempfile.TemporaryDirectory() as t:
            g = growth.update(t, "v", [("a", 10), ("b", 5)], 1, D1)
            self.assertEqual(g["first_seen"], {"a": "", "b": ""})  # erster Lauf = Ausgangsstand
            self.assertEqual(g["baseline"], "2026-06-14")
            g = growth.update(t, "v", [("a", 12), ("c", 3)], 2, D2)
            self.assertEqual(g["first_seen"], {"a": "", "c": "2026-06-15"})  # b fällt weg
            self.assertEqual(g["days"]["2026-06-15"], {"notes": 2, "words": 15, "links": 2, "n0": 2, "w0": 15})
            self.assertEqual(g["days"]["2026-06-14"]["words"], 15)
            g = growth.update(t, "v", [("a", 12), ("c", 3), ("d", 7)], 2, D2)  # zweiter Lauf am selben Tag
            self.assertEqual(g["first_seen"]["c"], "2026-06-15")
            self.assertEqual((g["days"]["2026-06-15"]["n0"], g["days"]["2026-06-15"]["w0"]), (2, 15))  # bleibt

    def test_delta_within_first_day(self):
        with tempfile.TemporaryDirectory() as t:
            growth.update(t, "v", [("a", 10)], 0, D2)
            g = growth.update(t, "v", [("a", 10), ("b", 5)], 0, D2)
            self.assertEqual(g["days"]["2026-06-15"], {"notes": 2, "words": 15, "links": 0, "n0": 1, "w0": 10})

    def test_old_days_dropped_and_bad_file(self):
        with tempfile.TemporaryDirectory() as t:
            growth.update(t, "v", [("a", 1)], 0, date(2025, 1, 1))
            g = growth.update(t, "v", [("a", 1)], 0, D2)
            self.assertEqual(list(g["days"]), ["2026-06-15"])
            (Path(t) / "vaults/v/growth.json").write_text("kaputt")
            self.assertEqual(growth.load(t, "v"), {})


if __name__ == "__main__":
    unittest.main()
