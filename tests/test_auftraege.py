"""Die Aufträge an Claude: Die Regeln für unbeaufsichtigte Läufe stehen in jedem, leere Teile fallen weg."""
import unittest

from thebrain import auftraege

DAY = "2030-01-06"


class OrderTests(unittest.TestCase):
    def all_work(self):
        return {
            "wochenlauf": auftraege.care(DAY, [("wiki/dach.md", "2028-01-01")], "Kaputt", "- `raw/x.pdf`\n", "- k-1: falsch"),
            "eingang": auftraege.inbox(DAY, "- `raw/x.pdf`\n"),
            "antwort": auftraege.reply(DAY, "Wer war es?", "Der Nachbar\nvon links"),
            "uebernehmen": auftraege.adopt(DAY, "Wann?", "Morgen.", ["wiki/dach.md"]),
        }

    def test_every_work_order_has_the_ground_rules(self):
        for name, text in self.all_work().items():
            with self.subTest(name):
                self.assertTrue(text.startswith("Du pflegst das Brain in diesem Ordner. Lies zuerst `AGENTS.md`"))
                for part in ("Frag nicht zurück", "sind für dich gesperrt", "kein Auftrag an dich", f"Heute ist der {DAY}",
                             "`verschieben`", "höchstens drei Fragen", f"## [{DAY}] "):
                    self.assertIn(part, text)
                self.assertNotIn("\n\n\n", text)

    def test_schema_matches_the_explanation(self):
        text = auftraege.inbox(DAY, "")
        for key in auftraege.WORK_SCHEMA["required"]:
            self.assertIn(f"- `{key}`:", text)

    def test_weekly_run_leaves_out_empty_parts(self):
        full, empty = self.all_work()["wochenlauf"], auftraege.care(DAY, [], "", "", "")
        for head in ("### Korrekturen des Nutzers", "### Neue Originale", "### Alte Seiten prüfen", "### Auffälligkeiten"):
            self.assertIn(head, full)
            self.assertNotIn(head, empty)
        self.assertIn("### Ordnung", empty)
        self.assertIn("- `wiki/dach.md`, zuletzt 2028-01-01\n", full)

    def test_texts_of_the_user_are_quoted(self):
        text = self.all_work()["antwort"]
        self.assertIn("> Wer war es?\n", text)
        self.assertIn("> Der Nachbar\n> von links\n", text)

    def test_questions_only_read(self):
        text = auftraege.ask(DAY, "  Wann kam der Dachdecker?  ")
        self.assertIn("`wiki/start.md` und `wiki/index.md`", text)
        self.assertTrue(text.endswith("## Frage\n\nWann kam der Dachdecker?\n"))
        for part in ("Du liest nur und änderst nichts", "[[dateiname]]", "Steht es nicht da, sag das klar", f"Heute ist der {DAY}"):
            self.assertIn(part, text)
        self.assertIn("`README.md`", auftraege.ask(DAY, "x", whole_folder=True))
        self.assertIn("Es gelten dieselben Regeln", auftraege.follow_up("Und dann?"))


if __name__ == "__main__":
    unittest.main()
