"""Die Regeln eines Brains: Vorlage, Lesen, Prüfen, Ändern, Wegweiser."""
import re
import tempfile
import unittest
from pathlib import Path

from tests.helpers import make_vault
from thebrain import rules, vorlagen

AREAS = [("Haus", "haus"), ("Geld und Verträge", "geld-und-vertraege")]
# Kern der Vorlage aus Version 0.10.1: verbietet das Verschieben und verlangt es, fragt nach und fragt nicht
ALT = """# Wissen Verein – Regeln für die KI

**Worum es geht:** Alles zum Verein.

## Aufbau
- `wiki/`: das Wissen
  - `mitglieder/` – Mitglieder

## Was ins Brain gehört

Nur Wissen, das passt. Bist du unsicher, fragst du kurz: „Ins Brain oder nicht?“

## Die Regeln

1. **Erst die Startseite:** Bei Fragen zuerst `wiki/start.md` lesen, dann `wiki/index.md`.
2. **Kurz antworten und die Fundstelle nennen.**
3. **Das Wiki pflegt sich selbst:** Erfährst du etwas Neues, trägst du es ohne Rückfrage ins Wiki ein, hältst Startseite,
   Index und Log aktuell. Doppelte Titel meldest du nur, du löschst und verschiebst nichts.
3a. **Sammelseiten nachziehen:** Im selben Arbeitsgang auch dort eintragen.
6. **Voreinstellungen:** Passwörter übernimmst du nicht. In `raw/` änderst du nie etwas.
7. **Jede Aussage hat eine Quelle.** Widersprechen sich zwei Quellen, markierst du das.
11. **Nichts löschen:** Erledigte Seiten verschiebst du nach `wiki/archiv/`.
12. **Diese Regeln ändern:** Diese Datei änderst du nur, wenn ich es sage oder nach Rückfrage.
"""


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.text = vorlagen.agents("Zuhause", "Haus, Garten und Verträge.", AREAS, "privat")

    def test_twelve_rules_in_three_groups(self):
        doc = rules.parse(self.text)
        self.assertEqual([r["nr"] for r in doc["rules"]][:12], [str(n) for n in range(1, 13)])
        groups = [r["group"] for r in doc["rules"]]
        self.assertEqual(list(dict.fromkeys(groups)), ["In jeder Sitzung", "Einmal pro Woche", "Immer", "Eigene Regeln"])
        self.assertEqual([groups.count(g) for g in dict.fromkeys(groups)][:3], [4, 4, 4])

    def test_names_purpose_and_areas(self):
        self.assertTrue(self.text.startswith("# Zuhause: Regeln für die KI\n"))
        self.assertIn("**Worum es geht:** Haus, Garten und Verträge.", self.text)
        self.assertIn("  - `geld-und-vertraege/`: Geld und Verträge\n", self.text)
        self.assertEqual(rules.about(self.text), {"name": "Zuhause", "purpose": "Haus, Garten und Verträge."})

    def test_kinds_add_their_own_rules(self):
        own = lambda kind: [r["text"] for r in rules.parse(vorlagen.agents("A", "", [], kind))["rules"][12:]]
        self.assertIn("nur Privates", " ".join(own("privat")))
        self.assertIn("Bewertungen", " ".join(own("dienstlich")))
        self.assertEqual(own("allgemein"), [])
        with self.assertRaises(ValueError):
            vorlagen.agents("A", "", [], "geheim")

    def test_short_enough_and_without_contradiction(self):
        for kind in vorlagen.KINDS:
            text = vorlagen.agents("A", "", AREAS, kind)
            self.assertLess(len(text.splitlines()), 100)
            self.assertEqual(rules.contradictions(rules.parse(text)), [])
            self.assertEqual(rules.missing_topics(text), [])

    def test_no_numbered_folder(self):
        self.assertNotRegex(self.text, r"\b\d\d [A-ZÄÖÜ][a-zäöü]+/")


class ParseTests(unittest.TestCase):
    def test_numbers_text_and_lines(self):
        doc = rules.parse(ALT)
        self.assertEqual([r["nr"] for r in doc["rules"]], ["1", "2", "3", "3a", "6", "7", "11", "12"])
        r3 = doc["rules"][2]
        self.assertIn("du löschst und verschiebst nichts.", r3["text"])  # Fortsetzungszeile gehört dazu
        lines = ALT.splitlines()
        self.assertTrue(lines[r3["line"] - 1].startswith("3. "))
        self.assertTrue(lines[r3["end"]].startswith("3a. "))
        self.assertEqual(r3["group"], "Die Regeln")

    def test_only_rule_sections_count(self):
        text = "# X\n\n## Ablauf\n1. Kaffee kochen\n2. Trinken\n\n## Regeln\n1. Nichts löschen\n\n```\n1. Beispiel\n```\n"
        self.assertEqual([r["text"] for r in rules.parse(text)["rules"]], ["Nichts löschen"])
        self.assertEqual(len(rules.parse("# X\n1. Eins\n2. Zwei\n")["rules"]), 2)  # keine Überschrift „Regeln“: alle

    def test_empty(self):
        self.assertEqual(rules.parse("")["rules"], [])


class ContentCheckTests(unittest.TestCase):
    def test_old_template_contradicts_itself(self):
        found = rules.contradictions(rules.parse(ALT))
        self.assertEqual([(c["id"], c["a"]["nr"], c["b"]["nr"]) for c in found],
                         [("verschieben", "3", "11"), ("fragen", "", "3")])
        fixed = ALT
        for c in found:
            self.assertTrue(c["fix"], c)
            fixed = rules.fix_contradiction(fixed, c["id"])
        self.assertEqual(rules.contradictions(rules.parse(fixed)), [])
        self.assertIn("Verschieben darfst du nur ins Archiv.", fixed)

    def test_unknown_wording_is_reported_without_a_fix(self):
        text = "## Regeln\n1. Du sollst niemals Dateien verschieben.\n2. Erledigtes verschiebst du ins Archiv.\n"
        found = rules.contradictions(rules.parse(text))
        self.assertEqual([(c["id"], c["fix"]) for c in found], [("verschieben", False)])

    def test_missing_topics_are_named_and_can_be_added(self):
        missing = rules.missing_topics(ALT)
        self.assertEqual([m["nr"] for m in missing], [5, 8])
        text = rules.add_topics(ALT, [m["nr"] for m in missing])
        self.assertEqual(rules.missing_topics(text), [])
        doc = rules.parse(text)
        self.assertEqual([r["nr"] for r in doc["rules"]][-2:], ["13", "14"])
        self.assertEqual(doc["rules"][-1]["group"], "Einmal pro Woche")
        self.assertEqual(text.index("## Was ins Brain gehört"), ALT.index("## Was ins Brain gehört"))  # sonst unverändert


class ChangeTextTests(unittest.TestCase):
    def test_shield_gives_every_topic_its_rule(self):
        """Vorlage: Regel 1 bis 12 an ihrem Platz, die eigenen für Privates kommen dazu."""
        text = vorlagen.agents("Zuhause", "Haus.", AREAS, "privat")
        out = rules.shield(text, rules.parse(text)["rules"])
        self.assertEqual([f["rule"] for f in out["fields"]], list(range(12)))
        self.assertTrue(all(f["there"] for f in out["fields"]))
        self.assertEqual(out["extra"], [12, 13])

    def test_shield_finds_rules_with_other_words_and_numbers(self):
        doc = rules.parse(ALT)["rules"]
        out = rules.shield(ALT, doc)
        gone = [t["nr"] for t in rules.missing_topics(ALT)]
        self.assertTrue(gone)
        self.assertEqual([i for i, f in enumerate(out["fields"], 1) if not f["there"]], gone)
        self.assertTrue(all(f["rule"] is None for f in out["fields"] if not f["there"]))
        named = {i: doc[f["rule"]]["nr"] for i, f in enumerate(out["fields"], 1) if f["rule"] is not None}
        self.assertEqual((named[1], named[3], named[10], named[11], named[12]), ("1", "3a", "6", "7", "12"))
        self.assertEqual([doc[i]["nr"] for i in out["extra"]], ["2"])

    def test_change_one_rule(self):
        text = rules.change_rule(ALT, 16, "2. **Kurz antworten und die Fundstelle nennen.**", "Antworte in einem Satz.")
        self.assertIn("\n2. Antworte in einem Satz.\n3. ", text)
        with self.assertRaises(ValueError):
            rules.change_rule(ALT, 16, "2. anderer Text", "x")  # Datei sieht inzwischen anders aus

    def test_change_a_rule_with_continuation_lines(self):
        r = rules.parse(ALT)["rules"][2]
        old = "\n".join(ALT.splitlines()[r["line"] - 1:r["end"]])
        text = rules.change_rule(ALT, r["line"], old, "Neu.\n\nZweiter Absatz.")
        self.assertIn("\n3. Neu.\n   Zweiter Absatz.\n3a. ", text)

    def test_remove_a_rule(self):
        text = rules.change_rule(ALT, 16, "2. **Kurz antworten und die Fundstelle nennen.**", "")
        self.assertEqual([r["nr"] for r in rules.parse(text)["rules"]], ["1", "3", "3a", "6", "7", "11", "12"])

    def test_add_own_rule(self):
        text = rules.add_rule(ALT, "Preise immer mit Währung.")
        self.assertTrue(text.endswith("### Eigene Regeln\n\n13. Preise immer mit Währung.\n"))
        text = rules.add_rule(text, "2. Noch eine")  # eine mitgetippte Nummer fällt weg
        self.assertTrue(text.endswith("13. Preise immer mit Währung.\n14. Noch eine\n"))
        with self.assertRaises(ValueError):
            rules.add_rule(ALT, "  ")

    def test_own_rule_goes_into_the_existing_section(self):
        base = vorlagen.agents("A", "", [], "privat")
        text = rules.add_rule(base, "Neu.")
        doc = rules.parse(text)
        self.assertEqual((doc["rules"][-1]["nr"], doc["rules"][-1]["group"]), ("15", "Eigene Regeln"))
        self.assertIn("\n## Form\n", text[text.index("15. Neu."):])


class VaultCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.agents = vorlagen.agents("Zuhause", "Haus und Garten.", AREAS, "privat")
        core = {f"Zuhause/wiki/{n}.md": "# x\n" for n in ("start", "index", "log", "meine-arbeitsregeln")}
        self.root = make_vault(Path(self.tmp.name) / "Tresor", {"Zuhause/AGENTS.md": self.agents,
                                                                 "Zuhause/CLAUDE.md": "@AGENTS.md\n", **core})
        self.brains = [{"rel": "Zuhause", "name": "Zuhause", "purpose": "Haus und Garten."}]

    def check(self, rel="Zuhause", brains=None):
        return rules.check(self.root, rel, brains if brains is not None else self.brains)

    def state(self, res):
        return {p["id"]: (p["ok"], p["fix"]) for p in res["checks"]}

    def test_signpost_is_missing_and_gets_written(self):
        res = self.check()
        self.assertEqual(self.state(res), {"wegweiser": (False, True), "widerspruch": (True, False),
                                           "themen": (True, False), "kern": (True, False), "laenge": (True, False)})
        self.assertEqual((res["file"], res["lines"]), ("Zuhause/AGENTS.md", len(self.agents.splitlines())))
        [c] = rules.fixes(self.root, "Zuhause", ["wegweiser"], self.brains, "Tresor")
        self.assertEqual((c.rel, c.expected), ("CLAUDE.md", None))
        text = c.new.decode("utf-8")
        self.assertIn("`Zuhause/AGENTS.md`", text)
        self.assertIn("(Haus und Garten)", text)
        (self.root / "CLAUDE.md").write_bytes(c.new)
        self.assertEqual(self.state(self.check())["wegweiser"], (True, False))

    def test_signpost_leaves_the_rest_of_the_file_alone(self):
        f = self.root / "CLAUDE.md"
        f.write_bytes("# Meine Regeln\r\n\r\nKurz antworten.\r\n".encode("utf-8"))
        [c] = rules.fixes(self.root, "Zuhause", ["wegweiser"], self.brains, "Tresor")
        self.assertTrue(c.new.startswith("# Meine Regeln\r\n\r\nKurz antworten.\r\n\r\n<!-- ".encode("utf-8")))
        self.assertNotIn(b"\n", c.new.replace(b"\r\n", b""))
        f.write_bytes(c.new)
        # Ein zweites Brain kommt dazu: der Abschnitt wird ersetzt, nicht noch einmal angehängt
        make_vault(self.root, {"Verein/AGENTS.md": "# Verein: Regeln für Claude\n"})
        two = self.brains + [{"rel": "Verein", "name": "Verein", "purpose": ""}]
        [c] = rules.fixes(self.root, "Verein", ["wegweiser"], two, "Tresor")
        text = c.new.decode("utf-8")
        self.assertEqual(text.count("Zuhause/AGENTS.md"), 1)
        self.assertEqual(text.count("Verein/AGENTS.md"), 1)
        self.assertEqual(text.count("Kurz antworten."), 1)

    def test_signpost_through_an_import(self):
        make_vault(self.root, {"CLAUDE.md": "@README.md\n", "README.md": "Lies Zuhause/AGENTS.md, wenn es passt.\n"})
        self.assertTrue(self.state(self.check())["wegweiser"][0])
        make_vault(self.root, {"CLAUDE.md": "`@README.md` ist nur ein Beispiel\n"})  # im Code zählt es nicht
        self.assertFalse(self.state(self.check())["wegweiser"][0])

    def test_brain_in_the_top_folder_needs_no_signpost(self):
        make_vault(self.root, {"AGENTS.md": self.agents, "CLAUDE.md": "@AGENTS.md\n"})
        self.assertNotIn("wegweiser", self.state(rules.check(self.root, "", self.brains)))

    def test_claude_md_must_point_to_the_rules(self):
        f = self.root / "Zuhause/CLAUDE.md"
        f.unlink()
        self.assertEqual(self.state(self.check())["claude"], (False, True))
        [c] = rules.fixes(self.root, "Zuhause", ["claude"], self.brains, "Tresor")
        self.assertEqual((c.rel, c.expected, c.new), ("Zuhause/CLAUDE.md", None, b"@AGENTS.md\n"))
        f.write_text("# Eigenes\n", encoding="utf-8")
        [c] = rules.fixes(self.root, "Zuhause", ["claude"], self.brains, "Tresor")
        self.assertEqual(c.new, b"@AGENTS.md\n\n# Eigenes\n")

    def test_rules_only_in_claude_md_are_fine(self):
        (self.root / "Zuhause/AGENTS.md").unlink()
        (self.root / "Zuhause/CLAUDE.md").write_text(self.agents, encoding="utf-8")
        res = self.check()
        self.assertEqual(res["file"], "Zuhause/CLAUDE.md")
        self.assertNotIn("claude", self.state(res))
        self.assertEqual(len(res["rules"]), 14)

    def test_rules_for_an_ai_that_does_not_load_them_itself(self):
        """Von außen nach innen, jede Datei einmal, ohne Ausgeschlossenes und ohne etwas von außerhalb."""
        make_vault(self.root, {"CLAUDE.md": "# Oben\n\n@Privat/geheim.md\n@../fremd.md\n@mehr.md\n", "mehr.md": "Kurz antworten.\n", "Privat/geheim.md": "Tagebuch\n",
                               "Zuhause/CLAUDE.md": "@AGENTS.md\n", "Verein/AGENTS.md": "Regeln des Vereins\n"})
        (self.root.parent / "fremd.md").write_text("Von draußen\n", encoding="utf-8")
        text = rules.loaded(self.root, "Zuhause", ["Privat/"])
        self.assertLess(text.index("## Aus CLAUDE.md"), text.index("## Aus Zuhause/AGENTS.md"))
        self.assertIn("Kurz antworten.", text)
        self.assertEqual(text.count("Nichts löschen"), rules.loaded(self.root, "Zuhause", alone=True).count("Nichts löschen"), "nicht doppelt")
        for missing in ("Tagebuch", "Von draußen", "Regeln des Vereins", "## Aus Zuhause/CLAUDE.md"):
            self.assertNotIn(missing, text)
        alone = rules.loaded(self.root, "Zuhause", alone=True)
        self.assertNotIn("Kurz antworten.", alone)
        self.assertTrue(alone.startswith("## Aus Zuhause/AGENTS.md"))
        self.assertEqual(rules.loaded(self.root / "Privat", ""), "")

    def test_missing_core_pages(self):
        (self.root / "Zuhause/wiki/log.md").unlink()
        self.assertEqual(self.state(self.check())["kern"], (False, True))
        [c] = rules.fixes(self.root, "Zuhause", ["kern"], self.brains, "Tresor", today="2030-01-06")
        self.assertEqual((c.rel, c.expected), ("Zuhause/wiki/log.md", None))
        self.assertIn(b"2030-01-06", c.new)

    def test_all_fixes_together_touch_each_file_once(self):
        make_vault(self.root, {"Alt/AGENTS.md": ALT, "Alt/wiki/start.md": "# Start\n"})
        brains = self.brains + [{"rel": "Alt", "name": "Alt", "purpose": ""}]
        res = self.check("Alt", brains)
        self.assertEqual({k for k, (ok, _) in self.state(res).items() if not ok},
                         {"wegweiser", "claude", "widerspruch", "themen", "kern"})
        todo = [p["id"] for p in res["checks"] if p["fix"]]
        changes = rules.fixes(self.root, "Alt", todo, brains, "Tresor", today="2030-01-06")
        self.assertEqual(len({c.rel for c in changes}), len(changes))
        for c in changes:
            make_vault(self.root, {c.rel: c.new})
        self.assertEqual({k for k, (ok, _) in self.state(self.check("Alt", brains)).items() if not ok}, set())

    def test_too_long(self):
        with open(self.root / "Zuhause/AGENTS.md", "a", encoding="utf-8") as f:
            f.write("\nMehr Text\n" * 120)
        self.assertEqual(self.state(self.check())["laenge"], (False, False))

    def test_no_rules_at_all(self):
        (self.root / "Zuhause/AGENTS.md").unlink()
        (self.root / "Zuhause/CLAUDE.md").unlink()
        res = self.check()
        self.assertEqual((res["file"], res["rules"]), ("", []))
        self.assertEqual(self.state(res)["regeln"], (False, True))
        changes = rules.fixes(self.root, "Zuhause", ["regeln"], self.brains, "Tresor")
        self.assertEqual([c.rel for c in changes], ["Zuhause/AGENTS.md", "Zuhause/CLAUDE.md"])


class NoNumberedFoldersTests(unittest.TestCase):
    """Die App gibt keinen nummerierten Ordner vor (Svens Wunsch vom 22.12.2026)."""

    def test_package_and_docs(self):
        root = Path(__file__).resolve().parents[1]
        pattern = re.compile(r"\b\d\d (?:Posteingang|Vorplanung|Projekte?|Wissen|Archiv|Vorlagen|Second Brain|Eingang|Notizen)")
        files = [p for p in (root / "thebrain").rglob("*") if p.suffix in (".py", ".js", ".html", ".css")]
        files += [root / "README.md", root / "README.en.md", root / "mac" / "Sources" / "main.swift"]
        found = [f"{p.relative_to(root)}: {m.group(0)}" for p in files if p.is_file()
                 for m in pattern.finditer(p.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
